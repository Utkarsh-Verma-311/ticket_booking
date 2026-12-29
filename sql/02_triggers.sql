-- =====================================================================
-- 02_triggers.sql  -  state machine enforcement + automatic audit log
--
-- Booking state machine (the ONLY legal transitions):
--
--     (new) --> WAITLISTED --> CONFIRMED --> CANCELLED
--        \          \                           ^
--         \          \-------------------------/ (waitlisted can cancel too)
--          \-> CONFIRMED  (when seats were available)
--
-- Illegal: CANCELLED -> anything, CONFIRMED -> WAITLISTED, insert as CANCELLED
--
-- Error messages start with a TAG (INVALID / CONFLICT / NOT_FOUND ...) that
-- the Python API turns into the right HTTP status code.
-- Run with:  mysql -u root -p ticket_booking < sql/02_triggers.sql
-- =====================================================================

DROP TRIGGER IF EXISTS trg_tiers_bi;
DROP TRIGGER IF EXISTS trg_bookings_bi;
DROP TRIGGER IF EXISTS trg_bookings_ai;
DROP TRIGGER IF EXISTS trg_bookings_bu;
DROP TRIGGER IF EXISTS trg_bookings_au;

DELIMITER $$

-- Business rule that a CHECK constraint cannot express (it needs other
-- rows): the tiers of one event may not sell more seats than the venue holds.
-- Also: a new tier always starts with every seat available.
CREATE TRIGGER trg_tiers_bi
BEFORE INSERT ON ticket_tiers
FOR EACH ROW
BEGIN
    DECLARE v_capacity  INT UNSIGNED;
    DECLARE v_existing  BIGINT UNSIGNED;

    SELECT v.capacity INTO v_capacity
      FROM events e JOIN venues v ON v.venue_id = e.venue_id
     WHERE e.event_id = NEW.event_id;

    SELECT COALESCE(SUM(total_quantity), 0) INTO v_existing
      FROM ticket_tiers WHERE event_id = NEW.event_id;

    IF v_existing + NEW.total_quantity > v_capacity THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'INVALID: total tickets of the event would exceed the venue capacity';
    END IF;

    SET NEW.available_quantity = NEW.total_quantity;
END$$

-- A booking can only be created as CONFIRMED or WAITLISTED.
CREATE TRIGGER trg_bookings_bi
BEFORE INSERT ON bookings
FOR EACH ROW
BEGIN
    IF NEW.status = 'CANCELLED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'INVALID: a booking cannot be created as CANCELLED';
    END IF;
END$$

-- Log the birth of every booking.
CREATE TRIGGER trg_bookings_ai
AFTER INSERT ON bookings
FOR EACH ROW
BEGIN
    INSERT INTO booking_status_log (booking_id, old_status, new_status)
    VALUES (NEW.booking_id, NULL, NEW.status);
END$$

-- Enforce the state machine and freeze the columns that must never change.
CREATE TRIGGER trg_bookings_bu
BEFORE UPDATE ON bookings
FOR EACH ROW
BEGIN
    IF NEW.user_id <> OLD.user_id
       OR NEW.tier_id <> OLD.tier_id
       OR NEW.quantity <> OLD.quantity
       OR NEW.total_amount <> OLD.total_amount THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'INVALID: user, tier, quantity and amount of a booking are immutable';
    END IF;

    IF OLD.status <> NEW.status THEN
        IF OLD.status = 'CANCELLED' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'CONFLICT: a cancelled booking cannot change state';
        ELSEIF OLD.status = 'CONFIRMED' AND NEW.status = 'WAITLISTED' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'CONFLICT: a confirmed booking cannot go back to the waitlist';
        END IF;
    END IF;
END$$

-- Log every real status change.
CREATE TRIGGER trg_bookings_au
AFTER UPDATE ON bookings
FOR EACH ROW
BEGIN
    IF OLD.status <> NEW.status THEN
        INSERT INTO booking_status_log (booking_id, old_status, new_status)
        VALUES (NEW.booking_id, OLD.status, NEW.status);
    END IF;
END$$

DELIMITER ;
