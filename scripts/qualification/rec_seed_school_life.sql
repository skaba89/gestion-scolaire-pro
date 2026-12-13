-- Notes et présences FICTIVES pour mesurer la charge sur une REC isolée.
--
-- Constat 2026-12-13 : la REC ne contenait ni note ni présence. Les parcours « notes et présences »,
-- « portail parent » et « tableaux de bord » étaient donc mesurés sur des tables vides.
--
--   psql -v ON_ERROR_STOP=1 -v confirm=REC_SYNTHETIQUE -v slug=<établissement fictif> \
--        -v jours=60 -v notes=20 -f rec_seed_school_life.sql
--
-- Refuse toute base dont le nom ne désigne pas une REC. Ne modifie aucune ligne existante.
-- Rejouable : sans effet si des lignes « CHARGE-REC » existent déjà pour l'établissement.
\if :{?confirm}
\else
  \echo 'Paramètre manquant : -v confirm=REC_SYNTHETIQUE'
  \quit
\endif
BEGIN;
SELECT set_config('charge.confirm', :'confirm', true), set_config('charge.slug', :'slug', true),
       set_config('charge.jours', :'jours', true), set_config('charge.notes', :'notes', true) \g /dev/null

DO $$
DECLARE
  tid uuid;
  jours int := current_setting('charge.jours')::int;
  notes int := current_setting('charge.notes')::int;
BEGIN
  IF current_setting('charge.confirm') <> 'REC_SYNTHETIQUE' THEN
    RAISE EXCEPTION 'confirmation absente';
  END IF;
  IF current_database() !~ '(^|_)rec(_|$)' THEN
    RAISE EXCEPTION 'base « % » refusée : le nom doit désigner une REC', current_database();
  END IF;
  SELECT id INTO tid FROM tenants WHERE slug = current_setting('charge.slug');
  IF tid IS NULL THEN RAISE EXCEPTION 'établissement introuvable'; END IF;
  PERFORM set_config('app.current_tenant_id', tid::text, true);

  IF EXISTS (SELECT 1 FROM attendance WHERE tenant_id = tid AND reason = 'CHARGE-REC') THEN
    RAISE NOTICE 'données de charge déjà présentes : rien à faire';
    RETURN;
  END IF;

  INSERT INTO attendance (id, tenant_id, date, status, reason, student_id, created_at, updated_at)
  SELECT gen_random_uuid(), tid, CURRENT_DATE - d,
         (ARRAY['PRESENT','PRESENT','PRESENT','PRESENT','PRESENT','PRESENT','PRESENT','ABSENT','LATE','EXCUSED'])
           [1 + abs(hashtext(s.id::text || d)) % 10],
         'CHARGE-REC', s.id, now(), now()
  FROM students s CROSS JOIN generate_series(0, jours - 1) d
  WHERE s.tenant_id = tid;

  -- Une évaluation par matière et par rang : le portail parent lit les notes à travers elles.
  INSERT INTO assessments (id, tenant_id, name, max_score, date, assessment_type, weight, description, subject_id,
                           created_at, updated_at)
  SELECT gen_random_uuid(), tid, 'Contrôle fictif ' || n, 20, now() - n * interval '1 day', 'QUIZ', 1, 'CHARGE-REC',
         m.ids[1 + n % cardinality(m.ids)], now(), now()
  FROM generate_series(1, notes) n
  CROSS JOIN (SELECT array_agg(id ORDER BY id) ids FROM subjects WHERE tenant_id = tid) m;

  INSERT INTO grades (id, tenant_id, student_id, assessment_id, subject_id, score, max_score, coefficient, comments,
                      created_at, updated_at)
  SELECT gen_random_uuid(), tid, s.id, e.id, e.subject_id,
         (abs(hashtext(s.id::text || e.name)) % 41) / 2.0, 20, 1, 'CHARGE-REC', e.date, now()
  FROM students s JOIN assessments e ON e.tenant_id = tid AND e.description = 'CHARGE-REC'
  WHERE s.tenant_id = tid;
END $$;

SELECT (SELECT count(*) FROM attendance a JOIN tenants t ON t.id = a.tenant_id WHERE t.slug = :'slug') AS presences,
       (SELECT count(*) FROM grades g JOIN tenants t ON t.id = g.tenant_id WHERE t.slug = :'slug') AS notes;
COMMIT;
ANALYZE attendance, grades;
