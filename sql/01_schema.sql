-- =====================================================================
-- 01_schema.sql  -  TABLES, KEYS, CONSTRAINTS, INDEXES
-- Event Ticket Booking System with Waitlisting
--
-- Entities:   users, venues, events, ticket_tiers, bookings,
--             booking_status_log
-- Relations:  venues 1--N events 1--N ticket_tiers 1--N bookings N--1 users
--             bookings 1--N booking_status_log   (audit trail)
-- Run with:   mysql -u root -p ticket_booking < sql/01_schema.sql
-- =====================================================================

-- Drop in reverse dependency order so the script can be re-run safely.
DROP TABLE IF EXISTS booking_status_log;
DROP TABLE IF EXISTS bookings;
DROP TABLE IF EXISTS ticket_tiers;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS venues;
DROP TABLE IF EXISTS users;

-- ---------------------------------------------------------------------
-- users: people who book tickets
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id     INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    full_name   VARCHAR(100)  NOT NULL,
    email       VARCHAR(150)  NOT NULL,
    phone       VARCHAR(15)   NULL,
    created_at  TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_users_email (email),
    CONSTRAINT chk_users_email CHECK (email LIKE '_%@_%.__%'),
    CONSTRAINT chk_users_name  CHECK (CHAR_LENGTH(TRIM(full_name)) >= 2)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- venues: physical places where events happen
-- ---------------------------------------------------------------------
CREATE TABLE venues (
    venue_id    INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    name        VARCHAR(120)  NOT NULL,
    city        VARCHAR(80)   NOT NULL,
    address     VARCHAR(255)  NULL,
    capacity    INT UNSIGNED  NOT NULL,
    PRIMARY KEY (venue_id),
    UNIQUE KEY uq_venue_name_city (name, city),
    CONSTRAINT chk_venue_capacity CHECK (capacity > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- events: one row per show. Cancelling an event keeps the row (status).
-- ---------------------------------------------------------------------
CREATE TABLE events (
    event_id     INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    venue_id     INT UNSIGNED  NOT NULL,
    title        VARCHAR(150)  NOT NULL,
    description  TEXT          NULL,
    event_date   DATETIME      NOT NULL,
    status       ENUM('ACTIVE','CANCELLED') NOT NULL DEFAULT 'ACTIVE',
    created_at   TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (event_id),
    -- RESTRICT: a venue that still hosts events cannot be deleted.
    CONSTRAINT fk_events_venue FOREIGN KEY (venue_id)
        REFERENCES venues (venue_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    -- Browsing = "active events ordered by date" -> composite index.
    KEY idx_events_status_date (status, event_date),
    KEY idx_events_venue (venue_id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- ticket_tiers: categories of ticket for an event (General, VIP, ...)
-- available_quantity is the live counter that booking logic locks on.
-- ---------------------------------------------------------------------
CREATE TABLE ticket_tiers (
    tier_id             INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    event_id            INT UNSIGNED   NOT NULL,
    tier_name           VARCHAR(50)    NOT NULL,
    price               DECIMAL(10,2)  NOT NULL,
    total_quantity      INT UNSIGNED   NOT NULL,
    available_quantity  INT UNSIGNED   NOT NULL,
    PRIMARY KEY (tier_id),
    -- CASCADE: deleting an event removes its tiers (bookings still RESTRICT,
    -- so an event with bookings can only be cancelled, never deleted).
    CONSTRAINT fk_tiers_event FOREIGN KEY (event_id)
        REFERENCES events (event_id) ON DELETE CASCADE ON UPDATE CASCADE,
    UNIQUE KEY uq_tier_per_event (event_id, tier_name),
    CONSTRAINT chk_tier_price CHECK (price >= 0),
    CONSTRAINT chk_tier_total CHECK (total_quantity > 0),
    -- The database itself makes overselling impossible:
    CONSTRAINT chk_tier_available CHECK (available_quantity <= total_quantity)
) ENGINE=InnoDB;
-- NOTE: available_quantity is UNSIGNED, so a decrement below 0 raises an
-- error ("BIGINT UNSIGNED value is out of range") and the whole
-- transaction rolls back.  This is a second safety net behind the row lock.

-- ---------------------------------------------------------------------
-- bookings: one row per purchase request.
--   CONFIRMED  -> tickets reserved (counted against available_quantity)
--   WAITLISTED -> in the queue, no tickets reserved
--   CANCELLED  -> terminal state; row kept for history
-- Queue order is booking_id (AUTO_INCREMENT = strictly increasing = FIFO).
-- ---------------------------------------------------------------------
CREATE TABLE bookings (
    booking_id    INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    user_id       INT UNSIGNED   NOT NULL,
    tier_id       INT UNSIGNED   NOT NULL,
    quantity      TINYINT UNSIGNED NOT NULL,
    status        ENUM('CONFIRMED','WAITLISTED','CANCELLED') NOT NULL,
    total_amount  DECIMAL(10,2)  NOT NULL,
    created_at    TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP
                                 ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (booking_id),
    CONSTRAINT fk_bookings_user FOREIGN KEY (user_id)
        REFERENCES users (user_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_bookings_tier FOREIGN KEY (tier_id)
        REFERENCES ticket_tiers (tier_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_booking_qty    CHECK (quantity BETWEEN 1 AND 6),
    CONSTRAINT chk_booking_amount CHECK (total_amount >= 0),
    -- The waitlist query is "WHERE tier_id = ? AND status = 'WAITLISTED'
    -- ORDER BY booking_id LIMIT 1".  This index answers it without a sort.
    KEY idx_bookings_queue (tier_id, status, booking_id),
    KEY idx_bookings_user  (user_id, status)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- booking_status_log: audit trail, filled automatically by triggers
-- ---------------------------------------------------------------------
CREATE TABLE booking_status_log (
    log_id      INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    booking_id  INT UNSIGNED  NOT NULL,
    old_status  ENUM('CONFIRMED','WAITLISTED','CANCELLED') NULL,
    new_status  ENUM('CONFIRMED','WAITLISTED','CANCELLED') NOT NULL,
    changed_at  TIMESTAMP(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (log_id),
    CONSTRAINT fk_log_booking FOREIGN KEY (booking_id)
        REFERENCES bookings (booking_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    KEY idx_log_booking (booking_id, changed_at)
) ENGINE=InnoDB;
