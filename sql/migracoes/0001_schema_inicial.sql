-- Estado do Orquestrador em Postgres: fonte da verdade (ver SDD).
-- Claim transacional: serial + fencing + claim + evento numa transacao so.
CREATE TABLE IF NOT EXISTS orq_missions (
  mission_id  text PRIMARY KEY,
  title       text NOT NULL DEFAULT '',
  state       text NOT NULL CHECK (state IN
    ('aguardando','executando','em_revisao','gate_bruno','concluida','bloqueada')),
  executor    text NOT NULL DEFAULT 'qwen',
  fencing     bigint NOT NULL DEFAULT 0 CHECK (fencing >= 0),
  lease_until timestamptz,
  result      jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orq_missions_fila
  ON orq_missions (state, created_at);
-- Serial global garantido por constraint, nao por leitura previa:
CREATE UNIQUE INDEX IF NOT EXISTS orq_uma_executando
  ON orq_missions ((1)) WHERE state = 'executando';

CREATE TABLE IF NOT EXISTS orq_claims (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  mission_id  text NOT NULL REFERENCES orq_missions(mission_id),
  fencing     bigint NOT NULL,
  executor    text NOT NULL,
  claimed_at  timestamptz NOT NULL DEFAULT now(),
  lease_until timestamptz NOT NULL,
  UNIQUE (mission_id, fencing)
);

CREATE TABLE IF NOT EXISTS orq_events (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  mission_id  text NOT NULL DEFAULT '',
  kind        text NOT NULL,
  detail      text NOT NULL DEFAULT '',
  at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orq_events_missao ON orq_events (mission_id, id);

CREATE OR REPLACE FUNCTION orq_enfileirar(p_id text, p_title text,
                                           p_executor text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_n int;
BEGIN
  INSERT INTO orq_missions (mission_id, title, state, executor)
  VALUES (p_id, coalesce(p_title,''), 'aguardando',
          coalesce(p_executor,'qwen'))
  ON CONFLICT (mission_id) DO NOTHING;
  GET DIAGNOSTICS v_n = ROW_COUNT;
  IF v_n = 0 THEN
    RETURN jsonb_build_object('ok', true, 'noop', 'ja_existe', 'id', p_id);
  END IF;
  INSERT INTO orq_events (mission_id, kind) VALUES (p_id, 'enfileirada');
  RETURN jsonb_build_object('ok', true, 'id', p_id, 'state', 'aguardando');
END $$;

CREATE OR REPLACE FUNCTION orq_claim(p_executor text, p_lease_s int)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_m orq_missions%ROWTYPE; v_busy text;
BEGIN
  -- Trava a linha executando (se houver) e a proxima da fila.
  SELECT mission_id INTO v_busy FROM orq_missions
   WHERE state = 'executando' AND lease_until > now()
   FOR UPDATE SKIP LOCKED;
  IF v_busy IS NOT NULL THEN
    RETURN jsonb_build_object('ok', false, 'motivo', 'serial_ocupado',
                              'executando', v_busy);
  END IF;
  SELECT * INTO v_m FROM orq_missions
   WHERE state = 'aguardando'
   ORDER BY created_at, mission_id
   FOR UPDATE SKIP LOCKED
   LIMIT 1;
  IF NOT FOUND THEN
    -- SKIP LOCKED esconde a missao sendo claimada: isso e serial
    -- ocupado, nao fila vazia.
    IF EXISTS (SELECT 1 FROM orq_missions
                WHERE state IN ('aguardando','executando')) THEN
      RETURN jsonb_build_object('ok', false, 'motivo', 'serial_ocupado');
    END IF;
    RETURN jsonb_build_object('ok', false, 'motivo', 'fila_vazia');
  END IF;
  UPDATE orq_missions
     SET state = 'executando', fencing = fencing + 1,
         executor = p_executor,
         lease_until = now() + make_interval(secs => p_lease_s)
   WHERE mission_id = v_m.mission_id
   RETURNING * INTO v_m;
  INSERT INTO orq_claims (mission_id, fencing, executor, lease_until)
  VALUES (v_m.mission_id, v_m.fencing, p_executor, v_m.lease_until);
  INSERT INTO orq_events (mission_id, kind, detail)
  VALUES (v_m.mission_id, 'claim', 'fencing=' || v_m.fencing);
  RETURN jsonb_build_object('ok', true, 'id', v_m.mission_id,
    'fencing', v_m.fencing, 'executor', p_executor,
    'lease_until', v_m.lease_until);
EXCEPTION WHEN unique_violation THEN
  -- Indice parcial orq_uma_executando: perdedor nomeado, nunca vazio.
  RETURN jsonb_build_object('ok', false, 'motivo', 'claim_perdido');
END $$;

CREATE OR REPLACE FUNCTION orq_resultado(p_id text, p_fencing bigint,
                                         p_outcome text, p_detail text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_m orq_missions%ROWTYPE; v_payload jsonb; v_state text;
BEGIN
  SELECT * INTO v_m FROM orq_missions
   WHERE mission_id = p_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('ok', false, 'motivo', 'missao_desconhecida');
  END IF;
  v_payload := jsonb_build_object('outcome', p_outcome,
                                  'detail', coalesce(p_detail,''));
  IF v_m.state IN ('em_revisao','gate_bruno','concluida','bloqueada') THEN
    IF v_m.result = v_payload THEN
      RETURN jsonb_build_object('ok', true, 'noop', 'resultado_repetido',
                                'id', p_id);
    END IF;
    INSERT INTO orq_events (mission_id, kind, detail)
    VALUES (p_id, 'erro_resultado_divergente', 'resultado_divergente');
    RETURN jsonb_build_object('ok', false, 'motivo', 'resultado_divergente');
  END IF;
  IF v_m.state <> 'executando' THEN
    RETURN jsonb_build_object('ok', false, 'motivo', 'estado_' || v_m.state);
  END IF;
  IF p_fencing <> v_m.fencing THEN
    INSERT INTO orq_events (mission_id, kind, detail)
    VALUES (p_id, 'erro_fencing_velho', 'fencing_velho');
    RETURN jsonb_build_object('ok', false, 'motivo', 'fencing_velho');
  END IF;
  v_state := CASE WHEN p_outcome = 'ok' THEN 'em_revisao' ELSE 'bloqueada' END;
  UPDATE orq_missions SET state = v_state, result = v_payload
   WHERE mission_id = p_id;
  INSERT INTO orq_events (mission_id, kind, detail)
  VALUES (p_id, 'resultado', v_state);
  RETURN jsonb_build_object('ok', true, 'id', p_id, 'state', v_state);
END $$;

CREATE OR REPLACE FUNCTION orq_heartbeat(p_id text, p_fencing bigint, p_lease_s int)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_n int;
BEGIN
  UPDATE orq_missions SET lease_until = now() + make_interval(secs => p_lease_s)
   WHERE mission_id = p_id AND state = 'executando' AND fencing = p_fencing;
  GET DIAGNOSTICS v_n = ROW_COUNT;
  IF v_n = 0 THEN RETURN jsonb_build_object('ok', false, 'motivo', 'fencing_velho_ou_estado'); END IF;
  RETURN jsonb_build_object('ok', true, 'id', p_id);
END $$;

CREATE OR REPLACE FUNCTION orq_watchdog()
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_ids text[];
BEGIN
  WITH vencidas AS (
    UPDATE orq_missions SET state = 'aguardando', lease_until = NULL
     WHERE state = 'executando' AND lease_until < now()
     RETURNING mission_id)
  SELECT coalesce(array_agg(mission_id), '{}') INTO v_ids FROM vencidas;
  INSERT INTO orq_events (mission_id, kind, detail)
  SELECT unnest(v_ids), 'watchdog_devolveu', 'lease_vencido';
  RETURN jsonb_build_object('ok', true, 'devolvidas', to_jsonb(v_ids));
END $$;

CREATE OR REPLACE FUNCTION orq_gate(p_id text, p_por text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE v_n int;
BEGIN
  UPDATE orq_missions SET state = 'concluida'
   WHERE mission_id = p_id AND state IN ('em_revisao','gate_bruno');
  GET DIAGNOSTICS v_n = ROW_COUNT;
  IF v_n = 0 THEN RETURN jsonb_build_object('ok', false, 'motivo', 'gate_estado_invalido'); END IF;
  INSERT INTO orq_events (mission_id, kind, detail) VALUES (p_id, 'gate', 'por ' || coalesce(p_por,'bruno'));
  RETURN jsonb_build_object('ok', true, 'id', p_id, 'state', 'concluida');
END $$;
