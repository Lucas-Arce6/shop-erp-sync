-- El cuaderno como lo dejaba la etapa 2, con cosas adentro. Lo usa test_p08_two_at_once.py para probar que
-- el hub nuevo lo abre sin perder nada.
CREATE TABLE history (
    id SERIAL NOT NULL,
    moment TIMESTAMP WITH TIME ZONE NOT NULL,
    order_id INTEGER,
    what VARCHAR NOT NULL,
    facts JSON NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_history_order_id ON history (order_id);
CREATE TABLE notices (
    id SERIAL NOT NULL,
    order_id INTEGER NOT NULL,
    topic VARCHAR NOT NULL,
    received TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX ix_notices_order_id ON notices (order_id);
CREATE TABLE orders (
    id INTEGER NOT NULL,
    state VARCHAR NOT NULL,
    shop_status VARCHAR,
    shop_modified TIMESTAMP WITH TIME ZONE,
    read TIMESTAMP WITH TIME ZONE,
    mark VARCHAR,
    tries INTEGER NOT NULL,
    sale_id INTEGER,
    sale_name VARCHAR,
    PRIMARY KEY (id)
);
CREATE TABLE sweeps (
    id SERIAL NOT NULL,
    shop_time TIMESTAMP WITH TIME ZONE NOT NULL,
    made TIMESTAMP WITH TIME ZONE NOT NULL,
    found INTEGER NOT NULL,
    turned_on JSON NOT NULL,
    PRIMARY KEY (id)
);
CREATE TABLE systems (
    name VARCHAR NOT NULL,
    down_since TIMESTAMP WITH TIME ZONE,
    detail VARCHAR,
    seen TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (name)
);
CREATE TABLE cases (
    id SERIAL NOT NULL,
    order_id INTEGER NOT NULL,
    reason VARCHAR NOT NULL,
    facts JSON NOT NULL,
    mark VARCHAR,
    opened TIMESTAMP WITH TIME ZONE NOT NULL,
    closed TIMESTAMP WITH TIME ZONE,
    closed_by VARCHAR,
    note VARCHAR,
    PRIMARY KEY (id),
    FOREIGN KEY(order_id) REFERENCES orders (id)
);
CREATE UNIQUE INDEX one_open_case_per_order ON cases (order_id) WHERE closed IS NULL;
CREATE TABLE pending (
    id SERIAL NOT NULL,
    order_id INTEGER NOT NULL,
    due TIMESTAMP WITH TIME ZONE NOT NULL,
    asked TIMESTAMP WITH TIME ZONE NOT NULL,
    why VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(order_id) REFERENCES orders (id)
);
CREATE INDEX ix_pending_due ON pending (due);
CREATE INDEX ix_pending_order_id ON pending (order_id);

CREATE OR REPLACE FUNCTION history_only_grows() RETURNS trigger LANGUAGE plpgsql AS
    $$ BEGIN RAISE EXCEPTION 'the history only grows'; END $$;
CREATE TRIGGER history_only_grows BEFORE UPDATE OR DELETE OR TRUNCATE ON history
    FOR EACH STATEMENT EXECUTE FUNCTION history_only_grows();

INSERT INTO orders VALUES
    (42, 'loaded', 'processing', '2026-12-28 12:00+00', '2026-12-28 12:01+00', 'a', 0, 7, 'S00007'),
    (43, 'new', 'processing', '2026-12-28 12:00+00', '2026-12-28 12:01+00', 'b', 2, NULL, NULL);
INSERT INTO cases (order_id, reason, facts, mark, opened)
    VALUES (43, 'unknown_code', '{"codes": ["LAMP-X"]}', 'b', '2026-12-28 12:01+00');
INSERT INTO pending (order_id, due, asked, why)
    VALUES (43, '2026-12-28 13:00+00', '2026-12-28 12:01+00', 'retry');
INSERT INTO history (moment, order_id, what, facts)
    VALUES ('2026-12-28 12:01+00', 42, 'loaded', '{"sale": "S00007"}');
