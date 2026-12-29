-- =====================================================================
-- 00_database.sql  -  creates the database (skip this file on a cloud
-- host where the database already exists and you cannot CREATE DATABASE)
-- =====================================================================
CREATE DATABASE IF NOT EXISTS ticket_booking
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_0900_ai_ci;
