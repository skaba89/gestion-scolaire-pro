import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/**
 * Qualification institutionnelle — inscription et données d'un élève
 * entre deux établissements sur vraie stack PostgreSQL/RLS.
 *
 * Ce parcours est autonome : il crée UNIQUEMENT un étudiant fictif et son
 * inscription dans l'établissement ULS. Aucun fournisseur externe contacté.
 */
test("l'établissement témoin ne peut consulter ni modifier un élève inscrit dans l'établissement A", async ({ request }) => {
  const owner = api(request, 'admin');
  const witness = api(request, 'witness');
  const yearResp = await owner.get('/academic-years/');
  expect(yearResp.status()).toBe(200);
  const years = (await yearResp.json()) as Array<{ id: string; is_current: boolean }>;
  const year = years.find((y) => y.is_current);
  expect(year, "année scolaire active nécessaire").toBeTruthy();

  const classroomsResp = await owner.get('/infrastructure/classrooms/');
  expect(classroomsResp.status()).toBe(200);
  const classrooms = (await classroomsResp.json()) as Array<{ id: string; academic_year_id?: string }>;
  const classroom = classrooms.find((c) => c.academic_year_id === year!.id);
  expect(classroom, "classe de l'année courante requise").toBeTruthy();

  const unique = Date.now().toString(36).toUpperCase();
  const registration = `E2E-INST-${unique}`;
  const created = await owner.post('/students/', {
    first_name: 'Demo', last_name: `Institution-${unique}`,
    registration_number: registration, date_of_birth: '2006-01-15', gender: 'FEMALE',
  });
  expect(created.status()).toBe(201);
  const studentId = (await created.json()).id as string;
  expect(studentId).toBeTruthy();

  const enrolled = await owner.post('/infrastructure/enrollments/', {
    student_id: studentId, class_id: classroom!.id, academic_year_id: year!.id,
  });
  expect(enrolled.ok()).toBe(true);
  const enrollmentId = (await enrolled.json()).id as string;
  expect(enrollmentId).toBeTruthy();

  // Contrôles positifs indispensables (sinon l'absence de fuite serait triviale).
  const ownerStudent = await owner.get(`/students/${studentId}/`);
  expect(ownerStudent.status()).toBe(200);
  expect((await ownerStudent.json()).registration_number).toBe(registration);
  const ownerRoster = await owner.get(`/infrastructure/enrollments/?class_id=${classroom!.id}&status=active`);
  expect(ownerRoster.status()).toBe(200);
  expect(((await ownerRoster.json()) as Array<{ id: string }>).some((e) => e.id === enrollmentId)).toBe(true);

  // L'administrateur du second établissement ne peut accéder aux ressources.
  expect((await witness.get(`/students/${studentId}/`)).status()).toBe(404);
  const foreignStudents = await witness.get(`/students/?search=${registration}`);
  expect(foreignStudents.status()).toBe(200);
  expect((await foreignStudents.json()).items.some((s: { id: string }) => s.id === studentId)).toBe(false);

  const witnessRoster = await witness.get(`/infrastructure/enrollments/?class_id=${classroom!.id}&status=active`);
  expect([200, 403, 404]).toContain(witnessRoster.status());
  if (witnessRoster.status() === 200) {
    const list = (await witnessRoster.json()) as Array<{ id: string; student_id: string }>;
    expect(list.some((e) => e.id === enrollmentId || e.student_id === studentId)).toBe(false);
  }

  // Un header tenant forcé ne peut autoriser la lecture ni la modification.
  const forcedHeaders = {
    Authorization: `Bearer ${tokenOf('witness')}`,
    'X-Tenant-ID': credentials().uls.id,
  };
  expect((await request.get(`${API}/students/${studentId}/`, { headers: forcedHeaders })).status()).toBe(404);
  expect((await request.patch(`${API}/students/${studentId}/`, {
    headers: forcedHeaders, data: { first_name: 'Intrusion' },
  })).status()).toBe(404);

  // L'enregistrement de l'établissement propriétaire est resté intact.
  const after = await owner.get(`/students/${studentId}/`);
  expect(after.status()).toBe(200);
  expect((await after.json()).first_name).toBe('Demo');
});
