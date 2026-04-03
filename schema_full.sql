-- ============================================================
-- NEXUS AI — FULL SCHEMA (Production)
-- Compatible with MySQL 5.7 and MySQL 8.x
-- Run with: mysql -u root -p < schema_full.sql
-- ============================================================

CREATE DATABASE IF NOT EXISTS chat_app CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE chat_app;

-- -----------------------------------------------
-- 1. USERS
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id            CHAR(36)     PRIMARY KEY,
    name          VARCHAR(100) NOT NULL,
    email         VARCHAR(150) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_verified   TINYINT(1)   NOT NULL DEFAULT 0,
    twofa_secret  VARCHAR(64)  NULL,
    twofa_enabled TINYINT(1)   NOT NULL DEFAULT 0,
    plan          VARCHAR(20)  NOT NULL DEFAULT 'free',
    role          VARCHAR(20)  NOT NULL DEFAULT 'user',
    created_at    DATETIME     DEFAULT CURRENT_TIMESTAMP,
    last_login    DATETIME     NULL,
    INDEX idx_email (email)
);

-- -----------------------------------------------
-- 2. CHATS
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS chats (
    id           CHAR(36)     PRIMARY KEY,
    user_id      CHAR(36)     NOT NULL,
    title        VARCHAR(255) DEFAULT 'New Chat',
    dataset_id   VARCHAR(36)  NULL,
    workspace_id VARCHAR(36)  NULL,
    created_at   DATETIME     DEFAULT CURRENT_TIMESTAMP,
    updated_at   DATETIME     DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_user_created (user_id, created_at)
);

-- -----------------------------------------------
-- 3. MESSAGES
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS messages (
    id         CHAR(36)           PRIMARY KEY,
    chat_id    CHAR(36)           NOT NULL,
    user_id    VARCHAR(36)        NULL,
    sender     ENUM('user','bot') NOT NULL,
    content    TEXT               NOT NULL,
    created_at DATETIME           DEFAULT CURRENT_TIMESTAMP,
    -- CASCADE ensures messages are deleted when parent chat is deleted
    FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE,
    INDEX idx_chat_created (chat_id, created_at)
);

-- -----------------------------------------------
-- 4. OTP CODES
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS otp_codes (
    id         CHAR(36)     PRIMARY KEY,
    user_id    CHAR(36)     NOT NULL,
    code       VARCHAR(10)  NOT NULL,
    expires_at DATETIME     NOT NULL,
    used       BOOLEAN      DEFAULT FALSE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_user_otp (user_id)
);

-- -----------------------------------------------
-- 5. DATASETS
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS datasets (
    id            VARCHAR(36)  PRIMARY KEY,
    user_id       VARCHAR(36)  NOT NULL,
    workspace_id  VARCHAR(36)  NULL,
    name          VARCHAR(255) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    file_path     VARCHAR(512) NOT NULL,
    row_count     INT          DEFAULT 0,
    col_count     INT          DEFAULT 0,
    file_size     BIGINT       DEFAULT 0,
    column_meta   LONGTEXT     NULL,
    is_active     TINYINT(1)   DEFAULT 0,
    created_at    DATETIME     DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME     DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_user_id (user_id),
    INDEX idx_user_active (user_id, is_active)
);

-- -----------------------------------------------
-- 6. USAGE TRACKING
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS usage_log (
    id         BIGINT       AUTO_INCREMENT PRIMARY KEY,
    user_id    VARCHAR(36)  NOT NULL,
    event_type VARCHAR(50)  NOT NULL,
    meta       TEXT         NULL,
    created_at DATETIME     DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_user_date      (user_id, created_at),
    INDEX idx_user_type_date (user_id, event_type, created_at)
);

-- -----------------------------------------------
-- 7. PLAN LIMITS
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS plan_limits (
    plan           VARCHAR(20) PRIMARY KEY,
    daily_messages INT         DEFAULT 50,
    max_datasets   INT         DEFAULT 3,
    max_rows       INT         DEFAULT 10000,
    max_file_mb    INT         DEFAULT 10,
    api_access     TINYINT(1)  DEFAULT 0,
    team_members   INT         DEFAULT 1
);

INSERT IGNORE INTO plan_limits VALUES
    ('free',       50,   3,   10000,    10,  0, 1),
    ('pro',        500,  20,  500000,   50,  1, 5),
    ('enterprise', 9999, 100, 9999999, 200,  1, 100);

-- -----------------------------------------------
-- 8. WORKSPACES
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS workspaces (
    id         VARCHAR(36)  PRIMARY KEY,
    name       VARCHAR(255) NOT NULL,
    owner_id   VARCHAR(36)  NOT NULL,
    created_at DATETIME     DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS workspace_members (
    workspace_id VARCHAR(36) NOT NULL,
    user_id      VARCHAR(36) NOT NULL,
    role         VARCHAR(20) NOT NULL DEFAULT 'viewer',
    joined_at    DATETIME    DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id)      REFERENCES users(id)      ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS workspace_invites (
    id           VARCHAR(36)  PRIMARY KEY,
    workspace_id VARCHAR(36)  NOT NULL,
    email        VARCHAR(255) NOT NULL,
    role         VARCHAR(20)  NOT NULL DEFAULT 'viewer',
    token        VARCHAR(64)  NOT NULL UNIQUE,
    accepted     TINYINT(1)   DEFAULT 0,
    expires_at   DATETIME     NOT NULL,
    created_at   DATETIME     DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_token (token)
);

-- -----------------------------------------------
-- 9. API KEYS
-- -----------------------------------------------
CREATE TABLE IF NOT EXISTS api_keys (
    id         VARCHAR(36)  PRIMARY KEY,
    user_id    VARCHAR(36)  NOT NULL,
    name       VARCHAR(100) NOT NULL DEFAULT 'Default',
    key_hash   VARCHAR(255) NOT NULL,
    prefix     VARCHAR(12)  NOT NULL,
    last_used  DATETIME     NULL,
    created_at DATETIME     DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_prefix (prefix)
);

-- -----------------------------------------------
-- MIGRATION: Add updated_at to chats if it doesn't exist
-- Run this manually if upgrading an existing schema:
-- ALTER TABLE chats ADD COLUMN updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP;
-- -----------------------------------------------

-- Verify: SHOW TABLES; SHOW CREATE TABLE messages;