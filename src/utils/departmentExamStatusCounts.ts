import { CHART_COLORS, CHART_STATUS } from "@/lib/chart-colors";

export interface ExamStatusCount {
  name: string;
  value: number;
  color: string;
}
type Exam = { status?: unknown; exam_date?: unknown };

/**
 * Accept the department API's {exams} response, arrays or paginated {items}.
 * An invalid result throws instead of reporting zero exams.
 */
export function buildDepartmentExamStatusCounts(
  response: unknown,
  startDate?: string,
  endDate?: string,
  expectedDepartmentId?: string,
): ExamStatusCount[] {
  // /department-portal/exams/ scopes to the authenticated user's department,
  // not the departmentId supplied by the surrounding dashboard. Never
  // misattribute one department's exams to another.
  if (expectedDepartmentId) {
    if (
      !response ||
      typeof response !== 'object' ||
      !('department' in response) ||
      !response.department ||
      typeof response.department !== 'object' ||
      !('id' in response.department) ||
      response.department.id !== expectedDepartmentId
    ) {
      throw new Error('Les examens ne correspondent pas au département sélectionné');
    }
  }
  let records: unknown;
  if (Array.isArray(response)) records = response;
  else if (response !== null && typeof response === 'object' && 'exams' in response) {
    records = (response as { exams: unknown }).exams;
  } else if (response !== null && typeof response === 'object' && 'items' in response) {
    records = (response as { items: unknown }).items;
  }
  if (!Array.isArray(records)) {
    throw new Error('Réponse des examens non conforme');
  }
  const counts = { scheduled: 0, completed: 0, cancelled: 0 };
  for (const item of records as Exam[]) {
    if (startDate || endDate) {
      const date = item?.exam_date;
      // Compare ISO calendar dates, not timestamps; invalid/missing exam
      // dates cannot be counted as exams during a given month.
      if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
      if (startDate && date < startDate) continue;
      if (endDate && date > endDate) continue;
    }
    const status = item?.status;
    if (status === 'scheduled' || status === 'completed' || status === 'cancelled') {
      counts[status]++;
    }
  }
  return [
    { name: 'Programmés', value: counts.scheduled, color: CHART_COLORS[0] },
    { name: 'Terminés', value: counts.completed, color: CHART_STATUS.good },
    { name: 'Annulés', value: counts.cancelled, color: CHART_STATUS.bad },
  ];
}
