-- =====================================================================
-- 06_queries.sql  -  showcase queries for your demo / viva
-- Run the whole file:   mysql -u root -p ticket_booking -t < sql/06_queries.sql
-- or paste one query at a time into the mysql prompt.
-- Each query names the RDBMS concept it demonstrates.
-- =====================================================================

-- 1. INNER JOIN (4 tables): the full catalogue with venue and ticket types
SELECT e.title, v.name AS venue, v.city, t.tier_name, t.price,
       t.available_quantity AS seats_left
FROM   events e
JOIN   venues v       ON v.venue_id = e.venue_id
JOIN   ticket_tiers t ON t.event_id = e.event_id
WHERE  e.status = 'ACTIVE'
ORDER  BY e.event_date, t.price;

-- 2. LEFT JOIN + IS NULL (anti-join): customers who never booked anything
SELECT u.user_id, u.full_name
FROM   users u
LEFT JOIN bookings b ON b.user_id = u.user_id
WHERE  b.booking_id IS NULL;

-- 3. GROUP BY + HAVING: events that made more than Rs 20,000 from confirmed bookings
SELECT e.title,
       SUM(b.quantity)     AS tickets_sold,
       SUM(b.total_amount) AS revenue
FROM   bookings b
JOIN   ticket_tiers t ON t.tier_id  = b.tier_id
JOIN   events e       ON e.event_id = t.event_id
WHERE  b.status = 'CONFIRMED'
GROUP  BY e.event_id, e.title
HAVING SUM(b.total_amount) > 20000
ORDER  BY revenue DESC;

-- 4. Subquery with an aggregate: customers who spent more than the average customer
SELECT u.full_name, SUM(b.total_amount) AS spent
FROM   bookings b
JOIN   users u ON u.user_id = b.user_id
WHERE  b.status = 'CONFIRMED'
GROUP  BY u.user_id, u.full_name
HAVING SUM(b.total_amount) > (
         SELECT AVG(per_user.total) FROM (
             SELECT SUM(total_amount) AS total
             FROM   bookings WHERE status = 'CONFIRMED'
             GROUP  BY user_id) AS per_user)
ORDER  BY spent DESC;

-- 5. Window function RANK(): ranking ticket types by revenue inside each event
SELECT e.title, t.tier_name,
       COALESCE(SUM(b.total_amount), 0) AS revenue,
       RANK() OVER (PARTITION BY e.event_id
                    ORDER BY COALESCE(SUM(b.total_amount), 0) DESC) AS rank_in_event
FROM   ticket_tiers t
JOIN   events e ON e.event_id = t.event_id
LEFT JOIN bookings b ON b.tier_id = t.tier_id AND b.status = 'CONFIRMED'
GROUP  BY e.event_id, e.title, t.tier_id, t.tier_name
ORDER  BY e.title, rank_in_event;

-- 6. Window function ROW_NUMBER(): the live waitlist with each person's place
SELECT t.tier_id, e.title, t.tier_name, u.full_name, b.quantity,
       ROW_NUMBER() OVER (PARTITION BY b.tier_id ORDER BY b.booking_id) AS place_in_queue
FROM   bookings b
JOIN   users u        ON u.user_id  = b.user_id
JOIN   ticket_tiers t ON t.tier_id  = b.tier_id
JOIN   events e       ON e.event_id = t.event_id
WHERE  b.status = 'WAITLISTED'
ORDER  BY t.tier_id, place_in_queue;

-- 7. EXISTS (correlated subquery): customers who hold a confirmed booking AND
--    are also queued somewhere else
SELECT u.full_name
FROM   users u
WHERE  EXISTS (SELECT 1 FROM bookings b WHERE b.user_id = u.user_id AND b.status = 'CONFIRMED')
  AND  EXISTS (SELECT 1 FROM bookings b WHERE b.user_id = u.user_id AND b.status = 'WAITLISTED');

-- 8. Conditional aggregation (CASE): booking status counts per event in one row
SELECT e.title,
       SUM(b.status = 'CONFIRMED')  AS confirmed,
       SUM(b.status = 'WAITLISTED') AS waitlisted,
       SUM(b.status = 'CANCELLED')  AS cancelled
FROM   events e
JOIN   ticket_tiers t ON t.event_id = e.event_id
LEFT JOIN bookings b  ON b.tier_id  = t.tier_id
GROUP  BY e.event_id, e.title;

-- 9. Views: the same data the website uses
SELECT * FROM v_event_summary ORDER BY revenue DESC;
SELECT * FROM v_tier_availability WHERE waiting_bookings > 0;

-- 10. INDEXING: the waitlist query is served by idx_bookings_queue
--     (tier_id, status, booking_id).  Look at "key" and "Extra" in the output:
--     key = idx_bookings_queue and NO "Using filesort" => already sorted by the index.
EXPLAIN
SELECT booking_id, quantity
FROM   bookings
WHERE  tier_id = 14 AND status = 'WAITLISTED'
ORDER  BY booking_id
LIMIT  1;

-- 11. AUDIT TRAIL (written by triggers): full life of one booking
SELECT l.log_id, l.booking_id, l.old_status, l.new_status, l.changed_at
FROM   booking_status_log l
WHERE  l.booking_id = 13
ORDER  BY l.log_id;

-- 12. INTEGRITY CHECK: seats must always balance.
--     total = available + seats held by CONFIRMED bookings.   Expected: 0 rows.
SELECT t.tier_id, t.total_quantity, t.available_quantity,
       COALESCE(SUM(CASE WHEN b.status = 'CONFIRMED' THEN b.quantity END), 0) AS held
FROM   ticket_tiers t
LEFT JOIN bookings b ON b.tier_id = t.tier_id
GROUP  BY t.tier_id, t.total_quantity, t.available_quantity
HAVING t.total_quantity <> t.available_quantity
       + COALESCE(SUM(CASE WHEN b.status = 'CONFIRMED' THEN b.quantity END), 0);

-- =====================================================================
-- LIVE DEMO: a real booking, a cancellation and an automatic promotion
-- (Indie Rock Night / General has 2 seats left and one person waiting for 4)
-- =====================================================================
-- a) look at the state of the tier
SELECT tier_id, available_quantity, waiting_bookings FROM v_tier_availability WHERE tier_id = 13;
-- b) cancel a 6-seat confirmed booking (booking 17, owned by user 8)
CALL sp_cancel_booking(17, 8, @promoted);
SELECT @promoted AS people_promoted_from_waitlist;
-- c) the waiting customer (booking 20) is now CONFIRMED, seats were adjusted
SELECT booking_id, status FROM bookings WHERE booking_id IN (17, 20);
SELECT tier_id, available_quantity, waiting_bookings FROM v_tier_availability WHERE tier_id = 13;

-- =====================================================================
-- TWO-TERMINAL DEMO of the row lock  (open two terminals with `mysql`)
-- Terminal A:   START TRANSACTION;
--               SELECT * FROM ticket_tiers WHERE tier_id = 1 FOR UPDATE;
--               -- (do not commit yet)
-- Terminal B:   CALL sp_book_tickets(1, 1, 1, @b, @s);
--               -- ...it HANGS: B waits for A's lock on tier 1.
-- Terminal A:   COMMIT;      -- B's booking completes instantly.
-- =====================================================================
