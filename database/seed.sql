-- APEA seed data
-- Default admin: admin@apea.local / Admin@123
USE apea_db;

INSERT IGNORE INTO users (email, full_name, password_hash, role_id, is_active)
SELECT 'admin@apea.local', 'APEA Admin',
       '$2b$12$EixZaYVK1fsbw1ZfbX3OXePaWxn96p36WQoeG6Lruj3vjPGga31lW',
       r.id, 1 FROM roles r WHERE r.name='admin';

INSERT IGNORE INTO users (email, full_name, password_hash, role_id, is_active)
SELECT 'engineer@apea.local', 'Plant Engineer',
       '$2b$12$EixZaYVK1fsbw1ZfbX3OXePaWxn96p36WQoeG6Lruj3vjPGga31lW',
       r.id, 1 FROM roles r WHERE r.name='engineer';

INSERT IGNORE INTO connector_configs (connector, sync_interval, enabled)
VALUES ('csv', 60, 0), ('ftp', 60, 0);

INSERT IGNORE INTO playbooks (name, scope, steps, active) VALUES
('High Temperature Response', 'temperature',
 JSON_ARRAY('Check coolant flow rates','Verify sensor calibration',
            'Reduce line speed by 10%','Notify shift supervisor'), 1),
('Vibration Anomaly', 'vibration',
 JSON_ARRAY('Stop the affected unit','Run vibration spectrum analysis',
            'Inspect bearings and mounts','Schedule maintenance window'), 1),
('Pressure Drop Alert', 'pressure',
 JSON_ARRAY('Check for pipe leaks','Inspect pump seals',
            'Verify gauge calibration','Escalate to maintenance'), 1);
