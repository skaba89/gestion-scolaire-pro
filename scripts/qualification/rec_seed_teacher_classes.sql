-- Classes, inscriptions et affectations FICTIVES pour une REC isolée, après rec_seed_school_life.sql.
--
-- Constat 2026-12-14 : un enseignant ne voit que les élèves de ses classes (#744). Sans classe, le parcours
-- « notes et présences » renvoie des listes vides et ne mesure rien.
--
--   psql -v ON_ERROR_STOP=1 -v confirm=REC_SYNTHETIQUE -v slug=<établissement fictif> \
--        -v enseignant=<uuid du compte enseignant fictif> -v effectif=40 -v classes=5 -f rec_seed_teacher_classes.sql
--
-- Répartit les élèves de charge sans inscription active en classes de « effectif » élèves, puis confie les
-- « classes » premières à l'enseignant. Refuse toute base dont le nom ne désigne pas une REC. Ne modifie
-- aucune ligne existante. Rejouable : sans effet si des classes « CHARGE-REC » existent déjà.
\if :{?confirm}
\else
  \echo 'Paramètre manquant : -v confirm=REC_SYNTHETIQUE'
  \quit
\endif
BEGIN;
SELECT set_config('charge.confirm', :'confirm', true), set_config('charge.slug', :'slug', true),
       set_config('charge.enseignant', :'enseignant', true), set_config('charge.effectif', :'effectif', true),
       set_config('charge.classes', :'classes', true) \g /dev/null

DO $$
DECLARE
  tid uuid;
  annee uuid;
  prof uuid := current_setting('charge.enseignant')::uuid;
  effectif int := current_setting('charge.effectif')::int;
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

  IF NOT EXISTS (SELECT 1 FROM user_roles WHERE user_id = prof AND tenant_id = tid AND role::text = 'TEACHER') THEN
    RAISE EXCEPTION 'ce compte n''est pas enseignant de l''établissement';
  END IF;
  SELECT id INTO annee FROM academic_years WHERE tenant_id = tid AND is_current ORDER BY id LIMIT 1;
  IF annee IS NULL THEN RAISE EXCEPTION 'aucune année scolaire courante'; END IF;

  IF EXISTS (SELECT 1 FROM classes WHERE tenant_id = tid AND name LIKE 'CHARGE-REC %') THEN
    RAISE NOTICE 'classes de charge déjà présentes : rien à faire';
    RETURN;
  END IF;

  CREATE TEMP TABLE repartition ON COMMIT DROP AS
  SELECT s.id AS student_id, 1 + (row_number() OVER (ORDER BY s.id) - 1) / effectif AS rang
  FROM students s
  WHERE s.tenant_id = tid
    AND EXISTS (SELECT 1 FROM attendance a WHERE a.student_id = s.id AND a.reason = 'CHARGE-REC')
    AND NOT EXISTS (SELECT 1 FROM enrollments e WHERE e.student_id = s.id AND UPPER(e.status) = 'ACTIVE');
  IF NOT EXISTS (SELECT 1 FROM repartition) THEN
    RAISE EXCEPTION 'aucun élève de charge à inscrire : lancer d''abord rec_seed_school_life.sql';
  END IF;

  INSERT INTO classes (id, tenant_id, name, capacity, academic_year_id, created_at, updated_at)
  SELECT gen_random_uuid(), tid, 'CHARGE-REC ' || lpad(rang::text, 3, '0'), effectif, annee, now(), now()
  FROM (SELECT DISTINCT rang FROM repartition) r;

  INSERT INTO enrollments (id, tenant_id, student_id, class_id, academic_year_id, enrollment_date, status,
                           created_at, updated_at)
  SELECT gen_random_uuid(), tid, r.student_id, c.id, annee, CURRENT_DATE, 'ACTIVE', now(), now()
  FROM repartition r JOIN classes c ON c.tenant_id = tid AND c.name = 'CHARGE-REC ' || lpad(r.rang::text, 3, '0');

  INSERT INTO teacher_assignments (tenant_id, user_id, classroom_id, academic_year_id)
  SELECT tid, prof, id, annee FROM classes
  WHERE tenant_id = tid AND name LIKE 'CHARGE-REC %'
  ORDER BY name LIMIT current_setting('charge.classes')::int;
END $$;

SELECT (SELECT count(*) FROM classes c JOIN tenants t ON t.id = c.tenant_id
        WHERE t.slug = :'slug' AND c.name LIKE 'CHARGE-REC %') AS classes,
       (SELECT count(*) FROM enrollments e JOIN classes c ON c.id = e.class_id JOIN tenants t ON t.id = c.tenant_id
        WHERE t.slug = :'slug' AND c.name LIKE 'CHARGE-REC %') AS inscriptions,
       (SELECT count(*) FROM teacher_assignments a JOIN classes c ON c.id = a.classroom_id
        WHERE a.user_id = :'enseignant' AND c.name LIKE 'CHARGE-REC %') AS classes_de_l_enseignant;
COMMIT;
ANALYZE classes, enrollments, teacher_assignments;
