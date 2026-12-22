-- Migracao 0002: contrato de produto v1 (outbox, idempotencia, chaves, versao)
CREATE TABLE IF NOT EXISTS orq_schema_version (
  version int PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
INSERT INTO orq_schema_version(version) VALUES (1) ON CONFLICT DO NOTHING;
INSERT INTO orq_schema_version(version) VALUES (2) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS orq_api_keys (
  key_id text PRIMARY KEY,
  client text NOT NULL, project text NOT NULL DEFAULT '*',
  key_hash text NOT NULL,  -- sha256 hex; segredo nunca em claro
  scopes text[] NOT NULL DEFAULT '{enqueue,claim,heartbeat,resultado,gate,read}',
  created_at timestamptz NOT NULL DEFAULT now(), revoked_at timestamptz);

CREATE TABLE IF NOT EXISTS orq_idempotency (
  client text NOT NULL, idem_key text NOT NULL,
  request_hash text NOT NULL, response jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (client, idem_key));

-- Outbox transacional: evento gravado na mesma transacao do estado.
CREATE TABLE IF NOT EXISTS orq_outbox (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  mission_id text NOT NULL DEFAULT '', kind text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  delivered_at timestamptz, attempts int NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS orq_outbox_pendentes
  ON orq_outbox (id) WHERE delivered_at IS NULL;

CREATE OR REPLACE FUNCTION orq_outbox_poll(p_limit int)
RETURNS jsonb LANGUAGE sql AS $$
  SELECT coalesce(jsonb_agg(to_jsonb(o) ORDER BY o.id), '[]'::jsonb)
  FROM (SELECT * FROM orq_outbox WHERE delivered_at IS NULL
        ORDER BY id LIMIT greatest(p_limit,1)) o $$;

CREATE OR REPLACE FUNCTION orq_outbox_ack(p_id bigint)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_n int;
BEGIN
  UPDATE orq_outbox SET delivered_at = now(), attempts = attempts + 1
   WHERE id = p_id AND delivered_at IS NULL;
  GET DIAGNOSTICS v_n = ROW_COUNT;
  RETURN jsonb_build_object('ok', true, 'ack', v_n > 0, 'id', p_id);
END $$;

CREATE OR REPLACE FUNCTION orq_events_to_outbox() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO orq_outbox (mission_id, kind, payload)
  VALUES (NEW.mission_id, NEW.kind,
          jsonb_build_object('event_id', NEW.id, 'detail', NEW.detail,
                             'at', NEW.at));
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS orq_events_outbox ON orq_events;
CREATE TRIGGER orq_events_outbox AFTER INSERT ON orq_events
  FOR EACH ROW EXECUTE FUNCTION orq_events_to_outbox();
