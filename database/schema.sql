-- ============================================================
-- APEA v2 — Full schema (idempotent)
-- CSV + FTP connectors, exceptions, tickets, trend_alerts, RCA
-- ============================================================
CREATE DATABASE IF NOT EXISTS apea_db
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE apea_db;

-- roles
CREATE TABLE IF NOT EXISTS roles (
  id          INT AUTO_INCREMENT PRIMARY KEY,
  name        VARCHAR(64) NOT NULL UNIQUE,
  description VARCHAR(255),
  created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
INSERT IGNORE INTO roles (name,description) VALUES
  ('admin','Full system access'),
  ('engineer','Can act on exceptions / RCA / tickets'),
  ('viewer','Read-only dashboard access');

-- users
CREATE TABLE IF NOT EXISTS users (
  id            INT AUTO_INCREMENT PRIMARY KEY,
  email         VARCHAR(255) NOT NULL UNIQUE,
  full_name     VARCHAR(255) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  role_id       INT NOT NULL,
  department    VARCHAR(128),
  is_active     TINYINT(1) NOT NULL DEFAULT 1,
  last_login_at DATETIME NULL,
  created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT fk_users_role FOREIGN KEY (role_id) REFERENCES roles(id),
  INDEX idx_users_email (email)
) ENGINE=InnoDB;

-- connector_configs (csv + ftp)
CREATE TABLE IF NOT EXISTS connector_configs (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  connector      ENUM('csv','ftp') NOT NULL UNIQUE,
  -- shared
  sync_interval  INT DEFAULT 60,
  enabled        TINYINT(1) DEFAULT 0,
  last_sync_at   DATETIME NULL,
  last_status    VARCHAR(64),
  last_error     TEXT,
  -- CSV fields
  file_path      VARCHAR(1024),
  delimiter      VARCHAR(4) DEFAULT ',',
  encoding       VARCHAR(32) DEFAULT 'utf-8',
  plant_col      VARCHAR(128) DEFAULT 'plant',
  dept_col       VARCHAR(128) DEFAULT 'department',
  machine_col    VARCHAR(128) DEFAULT 'machine',
  skip_rows      INT DEFAULT 0,
  -- FTP fields
  host           VARCHAR(512),
  port           INT DEFAULT 21,
  username       VARCHAR(255),
  password_enc   TEXT,
  remote_dir     VARCHAR(1024) DEFAULT '/',
  file_pattern   VARCHAR(128) DEFAULT '*.csv',
  protocol       VARCHAR(16) DEFAULT 'ftp',
  -- meta
  updated_by     INT,
  updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT fk_cc_user FOREIGN KEY (updated_by) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- sync_logs
CREATE TABLE IF NOT EXISTS sync_logs (
  id          BIGINT AUTO_INCREMENT PRIMARY KEY,
  connector   ENUM('csv','ftp') NOT NULL,
  started_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
  finished_at DATETIME NULL,
  status      ENUM('success','partial','failed') DEFAULT 'success',
  fetched     INT DEFAULT 0,
  upserted    INT DEFAULT 0,
  files_count INT DEFAULT 0,
  error       TEXT,
  INDEX idx_sl_connector_time (connector, started_at)
) ENGINE=InnoDB;

-- telemetry_events (raw ingested data)
CREATE TABLE IF NOT EXISTS telemetry_events (
  id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  plant      VARCHAR(64) NOT NULL,
  department VARCHAR(64),
  machine    VARCHAR(128),
  line       VARCHAR(64),
  metric     VARCHAR(128) NOT NULL,
  value      DOUBLE NOT NULL,
  unit       VARCHAR(32),
  source     ENUM('csv','ftp','api','kafka') DEFAULT 'csv',
  event_time DATETIME NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_te_plant (plant),
  INDEX idx_te_metric_time (metric, event_time),
  INDEX idx_te_source (source)
) ENGINE=InnoDB;

-- deviations / exceptions (detected by LLM)
CREATE TABLE IF NOT EXISTS deviations (
  id               BIGINT AUTO_INCREMENT PRIMARY KEY,
  plant            VARCHAR(64) NOT NULL,
  department       VARCHAR(64),
  machine          VARCHAR(128),
  line             VARCHAR(64),
  metric           VARCHAR(128) NOT NULL,
  expected_value   DOUBLE,
  actual_value     DOUBLE,
  deviation_pct    DOUBLE,
  severity         ENUM('low','medium','high','critical') NOT NULL DEFAULT 'low',
  confidence_score DOUBLE DEFAULT 0,
  detection_method VARCHAR(32) DEFAULT 'llm',
  description      TEXT,
  status           ENUM('open','acknowledged','resolved','suppressed') DEFAULT 'open',
  source           ENUM('csv','ftp','api','kafka') DEFAULT 'csv',
  event_time       DATETIME NOT NULL,
  created_at       DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_dev_severity (severity),
  INDEX idx_dev_status (status),
  INDEX idx_dev_plant (plant),
  INDEX idx_dev_metric (metric)
) ENGINE=InnoDB;

-- trend_alerts (same exception type ≥ N cycles)
CREATE TABLE IF NOT EXISTS trend_alerts (
  id            BIGINT AUTO_INCREMENT PRIMARY KEY,
  plant         VARCHAR(64) NOT NULL,
  department    VARCHAR(64),
  machine       VARCHAR(128),
  metric        VARCHAR(128) NOT NULL,
  severity      ENUM('low','medium','high','critical') NOT NULL,
  repeat_count  INT NOT NULL DEFAULT 1,
  first_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  last_seen_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  ticket_id     BIGINT NULL,
  INDEX idx_ta_plant_metric (plant, metric)
) ENGINE=InnoDB;

-- incidents (internal cluster per exception)
CREATE TABLE IF NOT EXISTS incidents (
  id           BIGINT AUTO_INCREMENT PRIMARY KEY,
  deviation_id BIGINT,
  title        VARCHAR(255) NOT NULL,
  description  TEXT,
  severity     ENUM('low','medium','high','critical') DEFAULT 'medium',
  status       ENUM('open','in_progress','resolved','closed') DEFAULT 'open',
  assigned_to  INT NULL,
  opened_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
  resolved_at  DATETIME NULL,
  CONSTRAINT fk_inc_dev  FOREIGN KEY (deviation_id) REFERENCES deviations(id) ON DELETE SET NULL,
  CONSTRAINT fk_inc_user FOREIGN KEY (assigned_to)  REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- tickets
CREATE TABLE IF NOT EXISTS tickets (
  id            BIGINT AUTO_INCREMENT PRIMARY KEY,
  incident_id   BIGINT NULL,
  ticket_ref    VARCHAR(32) NOT NULL UNIQUE,
  plant         VARCHAR(64),
  department    VARCHAR(64),
  machine       VARCHAR(128),
  issue         TEXT,
  assigned_to   VARCHAR(255),
  priority      ENUM('P1','P2','P3','P4') DEFAULT 'P3',
  status        ENUM('open','in_progress','resolved','closed') DEFAULT 'open',
  is_trend      TINYINT(1) DEFAULT 0,
  detect_time   DATETIME,
  raising_time  DATETIME DEFAULT CURRENT_TIMESTAMP,
  raw_payload   JSON,
  created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT fk_t_inc FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE SET NULL,
  INDEX idx_t_status   (status),
  INDEX idx_t_priority (priority),
  INDEX idx_t_plant    (plant)
) ENGINE=InnoDB;

-- rca_records
CREATE TABLE IF NOT EXISTS rca_records (
  id             BIGINT AUTO_INCREMENT PRIMARY KEY,
  deviation_id   BIGINT,
  incident_id    BIGINT,
  ticket_id      BIGINT,
  root_cause     TEXT,
  solution       TEXT,
  hypotheses     JSON,
  confidence     DOUBLE DEFAULT 0,
  evidence       JSON,
  generated_by   VARCHAR(64) DEFAULT 'llm_rca_agent',
  created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_rca_dev FOREIGN KEY (deviation_id) REFERENCES deviations(id) ON DELETE SET NULL,
  CONSTRAINT fk_rca_inc FOREIGN KEY (incident_id)  REFERENCES incidents(id)  ON DELETE SET NULL
) ENGINE=InnoDB;

-- notifications
CREATE TABLE IF NOT EXISTS notifications (
  id        BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id   INT,
  channel   ENUM('email','in_app','webhook') DEFAULT 'in_app',
  subject   VARCHAR(255),
  body      TEXT,
  payload   JSON,
  read_flag TINYINT(1) DEFAULT 0,
  sent_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_n_user_read (user_id, read_flag)
) ENGINE=InnoDB;

-- uploaded_documents (RAG)
CREATE TABLE IF NOT EXISTS uploaded_documents (
  id                BIGINT AUTO_INCREMENT PRIMARY KEY,
  filename          VARCHAR(512) NOT NULL,
  doc_type          VARCHAR(64),
  chroma_collection VARCHAR(128),
  chunk_count       INT DEFAULT 0,
  uploaded_by       INT,
  status            ENUM('pending','indexed','failed') DEFAULT 'pending',
  created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_doc_user FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- ai_conversations
CREATE TABLE IF NOT EXISTS ai_conversations (
  id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id    INT,
  session_id VARCHAR(64),
  role       ENUM('user','assistant','system','tool') NOT NULL,
  content    MEDIUMTEXT,
  citations  JSON,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_conv_session (session_id),
  CONSTRAINT fk_conv_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- playbooks
CREATE TABLE IF NOT EXISTS playbooks (
  id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  name       VARCHAR(255) NOT NULL,
  scope      VARCHAR(128),
  steps      JSON,
  active     TINYINT(1) DEFAULT 1,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- audit_logs
CREATE TABLE IF NOT EXISTS audit_logs (
  id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id    INT,
  action     VARCHAR(128) NOT NULL,
  entity     VARCHAR(64),
  entity_id  VARCHAR(64),
  payload    JSON,
  ip_addr    VARCHAR(64),
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_audit_user   (user_id),
  INDEX idx_audit_entity (entity, entity_id),
  CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;
