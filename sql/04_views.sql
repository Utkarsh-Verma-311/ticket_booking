-- =====================================================================
-- 04_views.sql  -  read-only views used by the website and by reports
-- Run with:  mysql -u root -p ticket_booking < sql/04_views.sql
-- =====================================================================

DROP VIEW IF EXISTS v_user_bookings;
DROP VIEW IF EXISTS v_event_summary;
DROP VIEW IF EXISTS v_tier_availability;

-- ---------------------------------------------------------------------
-- v_tier_availability: live seats + queue length for every tier
-- ---------------------------------------------------------------------
CREATE VIEW v_tier_availability AS
SELECT  t.tier_id,
        t.event_id,
        t.tier_name,
        t.price,
        t.total_quantity,
        t.available_quantity,
        t.total_quantity - t.available_quantity       AS sold_quantity,
        COALESCE(w.waiting_bookings, 0)               AS waiting_bookings,
        COALESCE(w.waiting_tickets, 0)                AS waiting_tickets
FROM    ticket_tiers t
LEFT JOIN (
        SELECT tier_id,
               COUNT(*)      AS waiting_bookings,
               SUM(quantity) AS waiting_tickets
        FROM   bookings
        WHERE  status = 'WAITLISTED'
        GROUP  BY tier_id
) w ON w.tier_id = t.tier_id;

-- ---------------------------------------------------------------------
-- v_event_summary: one row per event with venue, capacity, revenue, queue
-- (tiers and bookings are pre-aggregated in subqueries to avoid the
--  classic "join fan-out" that would multiply the numbers)
-- ---------------------------------------------------------------------
CREATE VIEW v_event_summary AS
SELECT  e.event_id,
        e.title,
        e.description,
        e.event_date,
        e.status,
        v.venue_id,
        v.name  AS venue_name,
        v.city,
        COALESCE(ts.total_tickets, 0)      AS total_tickets,
        COALESCE(ts.available_tickets, 0)  AS available_tickets,
        COALESCE(ts.total_tickets, 0) - COALESCE(ts.available_tickets, 0) AS sold_tickets,
        ts.min_price,
        COALESCE(bs.revenue, 0)            AS revenue,
        COALESCE(bs.waiting_bookings, 0)   AS waiting_bookings
FROM    events e
JOIN    venues v ON v.venue_id = e.venue_id
LEFT JOIN (
        SELECT event_id,
               SUM(total_quantity)     AS total_tickets,
               SUM(available_quantity) AS available_tickets,
               MIN(price)              AS min_price
        FROM   ticket_tiers
        GROUP  BY event_id
) ts ON ts.event_id = e.event_id
LEFT JOIN (
        SELECT t.event_id,
               SUM(CASE WHEN b.status = 'CONFIRMED'  THEN b.total_amount ELSE 0 END) AS revenue,
               SUM(CASE WHEN b.status = 'WAITLISTED' THEN 1 ELSE 0 END)              AS waiting_bookings
        FROM   bookings b
        JOIN   ticket_tiers t ON t.tier_id = b.tier_id
        GROUP  BY t.event_id
) bs ON bs.event_id = e.event_id;

-- ---------------------------------------------------------------------
-- v_user_bookings: everything the "My bookings" page needs, including the
-- person's place in the queue (window function ROW_NUMBER)
-- ---------------------------------------------------------------------
CREATE VIEW v_user_bookings AS
SELECT  b.booking_id,
        b.user_id,
        b.tier_id,
        b.quantity,
        b.status,
        b.total_amount,
        b.created_at,
        b.updated_at,
        t.tier_name,
        t.price,
        e.event_id,
        e.title       AS event_title,
        e.event_date,
        e.status      AS event_status,
        v.name        AS venue_name,
        v.city,
        q.queue_position
FROM    bookings b
JOIN    ticket_tiers t ON t.tier_id  = b.tier_id
JOIN    events e       ON e.event_id = t.event_id
JOIN    venues v       ON v.venue_id = e.venue_id
LEFT JOIN (
        SELECT booking_id,
               ROW_NUMBER() OVER (PARTITION BY tier_id ORDER BY booking_id) AS queue_position
        FROM   bookings
        WHERE  status = 'WAITLISTED'
) q ON q.booking_id = b.booking_id;
