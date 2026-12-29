-- =====================================================================
-- 07_unsafe_demo.sql  -  A DELIBERATELY BROKEN booking procedure
--
-- !!! NEVER USED BY THE APPLICATION !!!
-- It exists only so you can SHOW, in your viva, what goes wrong when you
-- skip the row lock.  tests/concurrency_demo.py runs it side by side with
-- the real sp_book_tickets.
--
-- The bug is the classic "check-then-act" / "lost update" race:
--   1. read available_quantity WITHOUT locking          (no FOR UPDATE)
--   2. decide based on that (possibly stale) number
--   3. write back "stale value - quantity"              (overwrites others)
-- DO SLEEP() widens the race window so it shows up reliably.
--
-- Run with:  mysql -u root -p ticket_booking < sql/07_unsafe_demo.sql
-- =====================================================================

DROP PROCEDURE IF EXISTS sp_book_tickets_UNSAFE;

DELIMITER $$

CREATE PROCEDURE sp_book_tickets_UNSAFE (
    IN  p_user_id     INT UNSIGNED,
    IN  p_tier_id     INT UNSIGNED,
    IN  p_quantity    INT,
    OUT o_booking_id  INT UNSIGNED,
    OUT o_status      VARCHAR(12)
)
BEGIN
    DECLARE v_available INT UNSIGNED;
    DECLARE v_price     DECIMAL(10,2);

    START TRANSACTION;

    -- BUG 1: plain SELECT, no FOR UPDATE -> nobody is kept waiting
    SELECT available_quantity, price INTO v_available, v_price
      FROM ticket_tiers WHERE tier_id = p_tier_id;

    DO SLEEP(0.05);            -- other buyers read the same stale number now

    IF v_available >= p_quantity THEN
        -- BUG 2: writes "what I saw - my quantity", erasing other buyers' work
        UPDATE ticket_tiers
           SET available_quantity = v_available - p_quantity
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

DELIMITER ;
