-- =====================================================================
-- 05_seed.sql  -  demo data (all fictional)
--
-- IMPORTANT: run right after 01_schema.sql on an EMPTY database, because
-- the rows below rely on AUTO_INCREMENT ids starting at 1.
-- Bookings are created by calling the real stored procedures, so seat
-- counters, waitlist order and the audit log are all consistent.
-- Event dates are relative to today, so the demo never expires.
-- Run with:  mysql -u root -p ticket_booking < sql/05_seed.sql
-- =====================================================================

-- ---------- venues (ids 1-5) ----------
INSERT INTO venues (name, city, address, capacity) VALUES
 ('Skyline Arena',          'Mumbai',    'Bandra Kurla Complex',        12000),
 ('Lakeside Amphitheatre',  'Bengaluru', 'Ulsoor Lake Road',             8000),
 ('The Laugh Loft',         'Pune',      'Koregaon Park Lane 5',          300),
 ('Capital Stadium',        'Delhi',     'Ring Road, Sarai Kale Khan',  40000),
 ('Heritage Hall',          'Delhi',     'Connaught Place, Block C',      600);

-- ---------- users (ids 1-15) ----------
INSERT INTO users (full_name, email, phone) VALUES
 ('Aarav Sharma',    'aarav.sharma@example.com',    '9810000001'),
 ('Diya Patel',      'diya.patel@example.com',      '9810000002'),
 ('Vihaan Gupta',    'vihaan.gupta@example.com',    '9810000003'),
 ('Ananya Iyer',     'ananya.iyer@example.com',     '9810000004'),
 ('Kabir Singh',     'kabir.singh@example.com',     '9810000005'),
 ('Ishita Nair',     'ishita.nair@example.com',     '9810000006'),
 ('Rohan Mehta',     'rohan.mehta@example.com',     '9810000007'),
 ('Saanvi Reddy',    'saanvi.reddy@example.com',    '9810000008'),
 ('Arjun Verma',     'arjun.verma@example.com',     '9810000009'),
 ('Meera Joshi',     'meera.joshi@example.com',     '9810000010'),
 ('Aditya Kulkarni', 'aditya.kulkarni@example.com', '9810000011'),
 ('Kiara Malhotra',  'kiara.malhotra@example.com',  '9810000012'),
 ('Reyansh Das',     'reyansh.das@example.com',     NULL),
 ('Tara Banerjee',   'tara.banerjee@example.com',   NULL),
 ('Neil Fernandes',  'neil.fernandes@example.com',  '9810000015');

-- ---------- events (ids 1-6) ----------
INSERT INTO events (venue_id, title, description, event_date) VALUES
 (1, 'Midnight Raga Live',
     'A fusion night of classical ragas and electronic beats.',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 20 DAY), '19:30:00')),
 (2, 'Techno Tide Festival',
     'Open-air electronic music festival with 12 live acts.',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 35 DAY), '16:00:00')),
 (3, 'Stand-Up Saturday',
     'Five comedians, one stage, zero filter.',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 10 DAY), '20:00:00')),
 (4, 'City Premier League Final',
     'The season finale. Bring your lucky jersey.',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 45 DAY), '18:30:00')),
 (5, 'Sitar & Strings Evening',
     'An intimate classical concert in a heritage hall.',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 14 DAY), '18:00:00')),
 (1, 'Indie Rock Night',
     'Four indie bands, one night. Very limited tickets!',
     TIMESTAMP(DATE_ADD(CURDATE(), INTERVAL 7 DAY), '19:00:00'));

-- ---------- ticket tiers (ids 1-14, in this order) ----------
-- (available_quantity is forced equal to total_quantity by a trigger)
INSERT INTO ticket_tiers (event_id, tier_name, price, total_quantity, available_quantity) VALUES
 (1, 'General',    1500.00, 200, 200),   -- tier 1
 (1, 'Premium',    3500.00,  50,  50),   -- tier 2
 (1, 'VIP',        8000.00,  10,  10),   -- tier 3
 (2, 'General',    2500.00, 300, 300),   -- tier 4
 (2, 'Fan Pit',    4500.00,  60,  60),   -- tier 5
 (3, 'Standard',    600.00,  80,  80),   -- tier 6
 (3, 'Front Row',  1200.00,  15,  15),   -- tier 7
 (4, 'Stand',       800.00, 500, 500),   -- tier 8
 (4, 'Club',       3000.00, 100, 100),   -- tier 9
 (4, 'Box',       12000.00,   6,   6),   -- tier 10
 (5, 'Standard',    500.00, 120, 120),   -- tier 11
 (5, 'Gold',       1200.00,  30,  30),   -- tier 12
 (6, 'General',     700.00,  20,  20),   -- tier 13
 (6, 'Backstage',  2000.00,   4,   4);   -- tier 14

-- ---------- bookings via the real procedures ----------
-- CALL sp_book_tickets(user_id, tier_id, quantity, @booking_id, @status)

-- Ordinary confirmed bookings
CALL sp_book_tickets( 1,  1, 2, @b, @s);
CALL sp_book_tickets( 2,  1, 4, @b, @s);
CALL sp_book_tickets( 3,  2, 2, @b, @s);
CALL sp_book_tickets( 4,  4, 3, @b, @s);
CALL sp_book_tickets( 5,  5, 2, @b, @s);
CALL sp_book_tickets( 6,  6, 4, @b, @s);
CALL sp_book_tickets( 7,  7, 2, @b, @s);
CALL sp_book_tickets( 8,  8, 6, @b, @s);
CALL sp_book_tickets( 9,  9, 4, @b, @s);
CALL sp_book_tickets(10, 11, 2, @b, @s);
CALL sp_book_tickets(11, 12, 3, @b, @s);
CALL sp_book_tickets(12,  1, 1, @b, @s);

-- A booking that is made and then cancelled (shows up in the audit log)
CALL sp_book_tickets(13,  6, 2, @cancel_me, @s);
CALL sp_cancel_booking(@cancel_me, 13, @p);

-- VIP tier (10 seats): nearly sold out (2 left) after two bookings
CALL sp_book_tickets( 1, 3, 4, @b, @s);
CALL sp_book_tickets( 2, 3, 4, @b, @s);

-- Box tier of the final (6 seats): partly sold
CALL sp_book_tickets(14, 10, 3, @b, @s);

-- Indie Rock Night / General (20 seats): 18 sold, then a request for 4
-- cannot fit (2 left) -> goes to the waitlist
CALL sp_book_tickets( 8, 13, 6, @b, @s);
CALL sp_book_tickets( 9, 13, 6, @b, @s);
CALL sp_book_tickets(10, 13, 6, @b, @s);
CALL sp_book_tickets(11, 13, 4, @b, @s);   -- WAITLISTED (needs 4, only 2 free)

-- Indie Rock Night / Backstage (4 seats): FIFO queue demonstration
CALL sp_book_tickets( 5, 14, 3, @b, @s);   -- CONFIRMED  (1 seat left)
CALL sp_book_tickets( 6, 14, 2, @b, @s);   -- WAITLISTED (needs 2, only 1 free)
CALL sp_book_tickets( 7, 14, 1, @b, @s);   -- WAITLISTED too! 1 seat IS free, but
                                           -- someone is already queued -> FIFO
