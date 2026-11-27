-- =====================================================================
-- Sistem Manajemen Laundry Berbasis AI
-- Database : laundry_management
-- Engine   : MySQL 8.0.16+ (CHECK constraint baru ditegakkan mulai versi ini)
-- =====================================================================

CREATE DATABASE IF NOT EXISTS laundry_management
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE laundry_management;

SET FOREIGN_KEY_CHECKS = 0;
DROP VIEW  IF EXISTS v_order_payment_summary;
DROP TABLE IF EXISTS chat_logs, receipts, promo_redemptions, promotion_services,
                     promotions, expenses, expense_categories, payments,
                     order_details, orders, services, customers,
                     telegram_users, admins;
SET FOREIGN_KEY_CHECKS = 1;

-- =====================================================================
-- A. PENGGUNA DAN PELANGGAN
-- =====================================================================

-- 1. ADMINS
CREATE TABLE admins (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name        VARCHAR(100)    NOT NULL,
  email       VARCHAR(150)    NOT NULL,
  password    VARCHAR(255)    NOT NULL COMMENT 'Password hash (bcrypt/argon2)',
  is_active   BOOLEAN         NOT NULL DEFAULT TRUE,
  created_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_admins_email (email)
) ENGINE=InnoDB;

-- 2. TELEGRAM_USERS
CREATE TABLE telegram_users (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  telegram_id  BIGINT          NOT NULL COMMENT 'ID Telegram (bisa melebihi INT)',
  username     VARCHAR(100)    NULL,
  full_name    VARCHAR(150)    NOT NULL,
  is_active    BOOLEAN         NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_telegram_users_telegram_id (telegram_id)
) ENGINE=InnoDB;

-- 3. CUSTOMERS
CREATE TABLE customers (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  name        VARCHAR(150)    NOT NULL,
  phone       VARCHAR(20)     NULL,
  address     TEXT            NULL,
  created_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_customers_name (name),
  KEY idx_customers_phone (phone)
) ENGINE=InnoDB;

-- =====================================================================
-- B. LAYANAN DAN TRANSAKSI
-- =====================================================================

-- 4. SERVICES
CREATE TABLE services (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  service_name    VARCHAR(100)    NOT NULL,
  price           DECIMAL(12,2)   NOT NULL,
  unit            VARCHAR(20)     NOT NULL DEFAULT 'kg' COMMENT 'kg, pcs, dll',
  estimated_days  INT             NOT NULL DEFAULT 1,
  is_active       BOOLEAN         NOT NULL DEFAULT TRUE,
  created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_services_name (service_name),
  CONSTRAINT chk_services_price CHECK (price >= 0),
  CONSTRAINT chk_services_days  CHECK (estimated_days >= 0)
) ENGINE=InnoDB;

-- 5. ORDERS
CREATE TABLE orders (
  id                    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_code            VARCHAR(30)     NOT NULL COMMENT 'Contoh: ORD-001',
  customer_id           BIGINT UNSIGNED NOT NULL,
  admin_id              BIGINT UNSIGNED NULL,
  telegram_user_id      BIGINT UNSIGNED NULL,
  order_date            DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  estimated_completion  DATETIME        NULL,
  subtotal              DECIMAL(12,2)   NOT NULL DEFAULT 0,
  discount_amount       DECIMAL(12,2)   NOT NULL DEFAULT 0,
  total_amount          DECIMAL(12,2)   NOT NULL DEFAULT 0,
  status                VARCHAR(30)     NOT NULL DEFAULT 'Menunggu',
  notes                 TEXT            NULL,
  created_at            TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at            TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_orders_code (order_code),
  KEY idx_orders_customer (customer_id),
  KEY idx_orders_status (status),
  KEY idx_orders_date (order_date),
  CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id)
    REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_orders_admin FOREIGN KEY (admin_id)
    REFERENCES admins (id) ON DELETE RESTRICT,
  CONSTRAINT fk_orders_telegram FOREIGN KEY (telegram_user_id)
    REFERENCES telegram_users (id) ON DELETE RESTRICT,
  CONSTRAINT chk_orders_source CHECK (
    (admin_id IS NOT NULL AND telegram_user_id IS NULL) OR
    (admin_id IS NULL AND telegram_user_id IS NOT NULL)
  ),
  CONSTRAINT chk_orders_status CHECK (
    status IN ('Menunggu','Diproses','Siap Diambil','Selesai','Dibatalkan')
  ),
  CONSTRAINT chk_orders_amounts CHECK (
    subtotal >= 0 AND discount_amount >= 0 AND total_amount >= 0
    AND discount_amount <= subtotal
  )
) ENGINE=InnoDB;

-- 6. ORDER_DETAILS
CREATE TABLE order_details (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id     BIGINT UNSIGNED NOT NULL,
  service_id   BIGINT UNSIGNED NOT NULL,
  quantity     DECIMAL(10,2)   NOT NULL,
  unit_price   DECIMAL(12,2)   NOT NULL COMMENT 'Snapshot harga saat transaksi (BR-03)',
  subtotal     DECIMAL(12,2)   NOT NULL COMMENT 'quantity x unit_price',
  description  TEXT            NULL,
  PRIMARY KEY (id),
  KEY idx_od_order (order_id),
  KEY idx_od_service (service_id),
  CONSTRAINT fk_od_order FOREIGN KEY (order_id)
    REFERENCES orders (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_od_service FOREIGN KEY (service_id)
    REFERENCES services (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT chk_od_quantity CHECK (quantity > 0),
  CONSTRAINT chk_od_price    CHECK (unit_price >= 0 AND subtotal >= 0)
) ENGINE=InnoDB;

-- 7. PAYMENTS
CREATE TABLE payments (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id        BIGINT UNSIGNED NOT NULL,
  amount          DECIMAL(12,2)   NOT NULL,
  payment_method  VARCHAR(30)     NOT NULL DEFAULT 'CASH' COMMENT 'CASH, TRANSFER, QRIS, dll',
  payment_status  VARCHAR(20)     NOT NULL DEFAULT 'BERHASIL',
  payment_date    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  notes           TEXT            NULL,
  created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_payments_order (order_id),
  KEY idx_payments_date_status (payment_date, payment_status),
  CONSTRAINT fk_payments_order FOREIGN KEY (order_id)
    REFERENCES orders (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT chk_payments_amount CHECK (amount > 0),
  CONSTRAINT chk_payments_status CHECK (
    payment_status IN ('BERHASIL','MENUNGGU','GAGAL','DIBATALKAN')
  )
) ENGINE=InnoDB;

-- =====================================================================
-- C. PENGELUARAN
-- =====================================================================

-- 8. EXPENSE_CATEGORIES
CREATE TABLE expense_categories (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  category_name  VARCHAR(100)    NOT NULL,
  description    TEXT            NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_expense_categories_name (category_name)
) ENGINE=InnoDB;

-- 9. EXPENSES
CREATE TABLE expenses (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  category_id       BIGINT UNSIGNED NOT NULL,
  admin_id          BIGINT UNSIGNED NULL,
  telegram_user_id  BIGINT UNSIGNED NULL,
  expense_code      VARCHAR(30)     NOT NULL COMMENT 'Contoh: EXP-001',
  description       TEXT            NOT NULL,
  amount            DECIMAL(12,2)   NOT NULL,
  expense_date      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  notes             TEXT            NULL,
  created_at        TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_expenses_code (expense_code),
  KEY idx_expenses_category (category_id),
  KEY idx_expenses_date (expense_date),
  CONSTRAINT fk_expenses_category FOREIGN KEY (category_id)
    REFERENCES expense_categories (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_expenses_admin FOREIGN KEY (admin_id)
    REFERENCES admins (id) ON DELETE RESTRICT,
  CONSTRAINT fk_expenses_telegram FOREIGN KEY (telegram_user_id)
    REFERENCES telegram_users (id) ON DELETE RESTRICT,
  CONSTRAINT chk_expenses_amount CHECK (amount > 0),
  CONSTRAINT chk_expenses_source CHECK (
    (admin_id IS NOT NULL AND telegram_user_id IS NULL) OR
    (admin_id IS NULL AND telegram_user_id IS NOT NULL)
  )
) ENGINE=InnoDB;

-- =====================================================================
-- D. PROMOSI
-- =====================================================================

-- 10. PROMOTIONS
CREATE TABLE promotions (
  id                   BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  admin_id             BIGINT UNSIGNED NOT NULL,
  promo_name           VARCHAR(100)    NOT NULL,
  promo_code           VARCHAR(30)     NOT NULL,
  description          TEXT            NULL,
  discount_type        VARCHAR(20)     NOT NULL COMMENT 'PERCENTAGE atau FIXED',
  discount_value       DECIMAL(12,2)   NOT NULL,
  minimum_transaction  DECIMAL(12,2)   NOT NULL DEFAULT 0,
  maximum_discount     DECIMAL(12,2)   NULL,
  start_date           DATETIME        NOT NULL,
  end_date             DATETIME        NOT NULL,
  usage_limit          INT             NULL COMMENT 'NULL = tanpa batas',
  is_active            BOOLEAN         NOT NULL DEFAULT TRUE,
  created_at           TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_promotions_code (promo_code),
  KEY idx_promotions_period (start_date, end_date),
  CONSTRAINT fk_promotions_admin FOREIGN KEY (admin_id)
    REFERENCES admins (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT chk_promotions_type CHECK (discount_type IN ('PERCENTAGE','FIXED')),
  CONSTRAINT chk_promotions_value CHECK (
    discount_value > 0
    AND (discount_type <> 'PERCENTAGE' OR discount_value <= 100)
  ),
  CONSTRAINT chk_promotions_min CHECK (minimum_transaction >= 0),
  CONSTRAINT chk_promotions_max CHECK (maximum_discount IS NULL OR maximum_discount > 0),
  CONSTRAINT chk_promotions_dates CHECK (end_date > start_date),
  CONSTRAINT chk_promotions_limit CHECK (usage_limit IS NULL OR usage_limit > 0)
) ENGINE=InnoDB;

-- 11. PROMOTION_SERVICES
CREATE TABLE promotion_services (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  promotion_id  BIGINT UNSIGNED NOT NULL,
  service_id    BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_promo_service (promotion_id, service_id),
  KEY idx_ps_service (service_id),
  CONSTRAINT fk_ps_promotion FOREIGN KEY (promotion_id)
    REFERENCES promotions (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_ps_service FOREIGN KEY (service_id)
    REFERENCES services (id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 12. PROMO_REDEMPTIONS
CREATE TABLE promo_redemptions (
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  promotion_id     BIGINT UNSIGNED NOT NULL,
  order_id         BIGINT UNSIGNED NOT NULL,
  discount_amount  DECIMAL(12,2)   NOT NULL,
  redeemed_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_redemptions_order (order_id),  -- BR-05: satu promosi per pesanan
  KEY idx_redemptions_promotion (promotion_id),
  CONSTRAINT fk_redemptions_promotion FOREIGN KEY (promotion_id)
    REFERENCES promotions (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_redemptions_order FOREIGN KEY (order_id)
    REFERENCES orders (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT chk_redemptions_amount CHECK (discount_amount >= 0)
) ENGINE=InnoDB;

-- =====================================================================
-- E. BUKTI TRANSAKSI DAN AI
-- =====================================================================

-- 13. RECEIPTS
CREATE TABLE receipts (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  order_id        BIGINT UNSIGNED NOT NULL,
  receipt_number  VARCHAR(30)     NOT NULL,
  pdf_path        VARCHAR(255)    NOT NULL,
  generated_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_receipts_order (order_id),
  UNIQUE KEY uq_receipts_number (receipt_number),
  CONSTRAINT fk_receipts_order FOREIGN KEY (order_id)
    REFERENCES orders (id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 14. CHAT_LOGS
CREATE TABLE chat_logs (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  telegram_user_id  BIGINT UNSIGNED NOT NULL,
  message           TEXT            NOT NULL,
  detected_intent   VARCHAR(100)    NULL,
  ai_response       TEXT            NULL,
  created_at        TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_chat_logs_user_time (telegram_user_id, created_at),
  CONSTRAINT fk_chat_logs_user FOREIGN KEY (telegram_user_id)
    REFERENCES telegram_users (id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- =====================================================================
-- VIEW BANTUAN: ringkasan pembayaran per pesanan
-- Hanya pembayaran BERHASIL yang dihitung (BR-07)
-- =====================================================================
CREATE VIEW v_order_payment_summary AS
SELECT
  o.id,
  o.order_code,
  o.customer_id,
  o.total_amount,
  COALESCE(SUM(CASE WHEN p.payment_status = 'BERHASIL' THEN p.amount END), 0) AS total_paid,
  o.total_amount
    - COALESCE(SUM(CASE WHEN p.payment_status = 'BERHASIL' THEN p.amount END), 0) AS remaining_amount
FROM orders o
LEFT JOIN payments p ON p.order_id = o.id
GROUP BY o.id, o.order_code, o.customer_id, o.total_amount;

-- =====================================================================
-- DATA AWAL (SEED)
-- Akun admin TIDAK di-seed di sini karena password harus di-hash oleh backend.
-- =====================================================================
INSERT INTO expense_categories (category_name, description) VALUES
  ('Bahan Baku',   'Deterjen, pelembut, pewangi, plastik kemasan'),
  ('Operasional',  'Listrik, air, gas, internet'),
  ('Gaji',         'Gaji dan upah karyawan'),
  ('Perawatan',    'Servis dan perawatan mesin'),
  ('Lain-lain',    'Pengeluaran di luar kategori lain');

INSERT INTO services (service_name, price, unit, estimated_days) VALUES
  ('Cuci Setrika', 7000, 'kg', 2),
  ('Cuci Kering',  5000, 'kg', 1),
  ('Setrika Saja', 4000, 'kg', 1),
  ('Dry Cleaning', 25000, 'pcs', 3);
