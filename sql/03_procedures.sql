-- =====================================================================
-- 03_procedures.sql  -  the transactional core of the system
--
-- CONCURRENCY STRATEGY (explain this in your viva):
--   Every procedure that changes seat counts first takes an EXCLUSIVE ROW
--   LOCK on the ticket_tiers row (SELECT ... FOR UPDATE).  InnoDB makes any
--   other transaction that wants the same tier wait until we COMMIT/ROLLBACK.
--   So "check seats" and "reserve seats" can never interleave between two
--   buyers => no overselling, no lost updates, no waitlist-order races.
--
--   Lock order is always:  tier row  ->  booking rows  (never reversed),
--   so two procedures can not deadlock each other on the same tier.
--
-- FIFO WAITLIST POLICY:
--   * If anybody is already waiting for a tier, a NEW request goes to the
--     back of the queue even if seats happen to be free (no queue jumping).
--   * When seats are released, the queue is served strictly in order.  If
--     the person at the head needs more seats than are free, we stop
--     (head-of-line blocking) instead of skipping ahead.
--
-- Run with:  mysql -u root -p ticket_booking < sql/03_procedures.sql
-- =====================================================================

DROP PROCEDURE IF EXISTS sp_book_tickets;
DROP PROCEDURE IF EXISTS sp_promote_waitlist;
DROP PROCEDURE IF EXISTS sp_cancel_booking;
DROP PROCEDURE IF EXISTS sp_cancel_event;

DELIMITER $$

-- ---------------------------------------------------------------------
-- sp_book_tickets: confirm the booking if seats are free and nobody is
-- queued, otherwise put the request on the waitlist.
-- OUT o_status is 'CONFIRMED' or 'WAITLISTED'.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_book_tickets (
    IN  p_user_id     INT UNSIGNED,
    IN  p_tier_id     INT UNSIGNED,
    IN  p_quantity    INT,
    OUT o_booking_id  INT UNSIGNED,
    OUT o_status      VARCHAR(12)
)
BEGIN
    DECLARE v_event_id   INT UNSIGNED;
    DECLARE v_available  INT UNSIGNED;
    DECLARE v_price      DECIMAL(10,2);
    DECLARE v_ev_status  VARCHAR(12);
    DECLARE v_ev_date    DATETIME;
    DECLARE v_waiting    INT DEFAULT 0;

    -- Any error => undo everything, then re-raise it to the caller.
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    -- ---- cheap validation before we take any lock ----
    IF p_quantity IS NULL OR p_quantity < 1 OR p_quantity > 6 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'INVALID: quantity must be between 1 and 6';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM users WHERE user_id = p_user_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_FOUND: user does not exist';
    END IF;

    START TRANSACTION;

    -- ---- 1. LOCK the tier row.  Concurrent buyers queue up right here. ----
    SELECT event_id, available_quantity, price
      INTO v_event_id, v_available, v_price
      FROM ticket_tiers
     WHERE tier_id = p_tier_id
       FOR UPDATE;

    IF v_event_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_FOUND: ticket tier does not exist';
    END IF;

    -- ---- 2. Is the event bookable? ----
    SELECT status, event_date INTO v_ev_status, v_ev_date
      FROM events WHERE event_id = v_event_id;

    IF v_ev_status <> 'ACTIVE' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'CONFLICT: this event has been cancelled';
    END IF;
    IF v_ev_date <= NOW() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'CONFLICT: this event has already taken place';
    END IF;

    -- ---- 3. Is anybody already waiting?  (locking read = latest data) ----
    SELECT COUNT(*) INTO v_waiting
      FROM bookings
     WHERE tier_id = p_tier_id AND status = 'WAITLISTED'
       FOR UPDATE;

    -- ---- 4. Decide: seats + empty queue => confirm; otherwise queue ----
    IF v_waiting = 0 AND v_available >= p_quantity THEN
        UPDATE ticket_tiers
           SET available_quantity = available_quantity - p_quantity
         WHERE tier_id = p_tier_id;
        SET o_status = 'CONFIRMED';
    ELSE
        SET o_status = 'WAITLISTED';
    END IF;

    INSERT INTO bookings (user_id, tier_id, quantity, status, total_amount)
    VALUES (p_user_id, p_tier_id, p_quantity, o_status, v_price * p_quantity);

    SET o_booking_id = LAST_INSERT_ID();

    COMMIT;
END$$

-- ---------------------------------------------------------------------
-- sp_promote_waitlist: INTERNAL helper.  Must be called inside a
-- transaction that already holds the tier lock.  Confirms waiting
-- bookings in FIFO order while seats last.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_promote_waitlist (
    IN  p_tier_id   INT UNSIGNED,
    OUT o_promoted  INT
)
BEGIN
    DECLARE v_avail  INT UNSIGNED;
    DECLARE v_id     INT UNSIGNED;
    DECLARE v_qty    INT UNSIGNED;

    SET o_promoted = 0;

    promote_loop: LOOP
        SELECT available_quantity INTO v_avail
          FROM ticket_tiers WHERE tier_id = p_tier_id FOR UPDATE;

        -- head of the queue = oldest WAITLISTED booking of this tier
        SET v_id = NULL;
        SELECT booking_id, quantity INTO v_id, v_qty
          FROM bookings
         WHERE tier_id = p_tier_id AND status = 'WAITLISTED'
         ORDER BY booking_id
         LIMIT 1
           FOR UPDATE;

        -- queue empty, or head does not fit => stop (strict FIFO)
        IF v_id IS NULL OR v_qty > v_avail THEN
            LEAVE promote_loop;
        END IF;

        UPDATE bookings SET status = 'CONFIRMED' WHERE booking_id = v_id;
        UPDATE ticket_tiers
           SET available_quantity = available_quantity - v_qty
         WHERE tier_id = p_tier_id;

        SET o_promoted = o_promoted + 1;
    END LOOP;
END$$

-- ---------------------------------------------------------------------
-- sp_cancel_booking: cancel a booking you own.  If it was CONFIRMED the
-- seats are released and the waitlist is promoted automatically.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_cancel_booking (
    IN  p_booking_id  INT UNSIGNED,
    IN  p_user_id     INT UNSIGNED,
    OUT o_promoted    INT
)
BEGIN
    DECLARE v_tier_id  INT UNSIGNED;
    DECLARE v_owner    INT UNSIGNED;
    DECLARE v_qty      INT UNSIGNED;
    DECLARE v_status   VARCHAR(12);
    DECLARE v_lock     INT;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET o_promoted = 0;

    -- tier_id never changes (trigger forbids it), so reading it first
    -- without a lock is safe and lets us respect the tier -> booking lock order.
    SET v_tier_id = NULL;
    SELECT tier_id INTO v_tier_id FROM bookings WHERE booking_id = p_booking_id;
    IF v_tier_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_FOUND: booking does not exist';
    END IF;

    START TRANSACTION;

    -- 1. tier lock first
    SELECT tier_id INTO v_lock FROM ticket_tiers WHERE tier_id = v_tier_id FOR UPDATE;

    -- 2. then the booking itself, re-read under lock
    SELECT user_id, quantity, status INTO v_owner, v_qty, v_status
      FROM bookings WHERE booking_id = p_booking_id FOR UPDATE;

    IF v_owner <> p_user_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'FORBIDDEN: this booking belongs to another user';
    END IF;
    IF v_status = 'CANCELLED' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'CONFLICT: booking is already cancelled';
    END IF;

    UPDATE bookings SET status = 'CANCELLED' WHERE booking_id = p_booking_id;

    -- Only a CONFIRMED booking was holding seats.
    IF v_status = 'CONFIRMED' THEN
        UPDATE ticket_tiers
           SET available_quantity = available_quantity + v_qty
         WHERE tier_id = v_tier_id;

        CALL sp_promote_waitlist(v_tier_id, o_promoted);
    END IF;

    COMMIT;
END$$

-- ---------------------------------------------------------------------
-- sp_cancel_event: admin action.  Cancels the event and every booking on
-- it (confirmed AND waitlisted) in one atomic transaction.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_cancel_event (
    IN  p_event_id        INT UNSIGNED,
    OUT o_bookings_voided INT
)
BEGIN
    DECLARE v_status VARCHAR(12);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET o_bookings_voided = 0;
    START TRANSACTION;

    SET v_status = NULL;
    SELECT status INTO v_status FROM events WHERE event_id = p_event_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_FOUND: event does not exist';
    END IF;
    IF v_status = 'CANCELLED' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'CONFLICT: event is already cancelled';
    END IF;

    -- lock every tier of the event (scanned in index order => no deadlocks)
    SELECT COUNT(*) INTO @_lock_count
      FROM ticket_tiers
     WHERE event_id = p_event_id
       FOR UPDATE;

    UPDATE bookings b
      JOIN ticket_tiers t ON t.tier_id = b.tier_id
       SET b.status = 'CANCELLED'
     WHERE t.event_id = p_event_id
       AND b.status <> 'CANCELLED';
    SET o_bookings_voided = ROW_COUNT();

    UPDATE ticket_tiers SET available_quantity = total_quantity WHERE event_id = p_event_id;
    UPDATE events SET status = 'CANCELLED' WHERE event_id = p_event_id;

    COMMIT;
END$$

DELIMITER ;
