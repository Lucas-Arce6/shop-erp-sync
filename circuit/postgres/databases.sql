-- Una base y un usuario para cada programa: el hub no puede leer la de Odoo, ni Odoo la del hub.
-- Postgres lo corre una sola vez, cuando está vacío.
\getenv odoo_password ODOO_DB_PASSWORD
\getenv hub_password HUB_DB_PASSWORD

CREATE ROLE odoo LOGIN PASSWORD :'odoo_password';
CREATE DATABASE odoo OWNER odoo TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C';
REVOKE CONNECT ON DATABASE odoo FROM PUBLIC;

CREATE ROLE hub LOGIN PASSWORD :'hub_password';
CREATE DATABASE hub OWNER hub;
REVOKE CONNECT ON DATABASE hub FROM PUBLIC;
