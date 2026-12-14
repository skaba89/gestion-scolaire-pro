"""
Operational table DDL for tables that have no SQLAlchemy ORM model.

These tables are referenced by SQL-based endpoints (library, inventory,
surveys, messaging, alumni, forums, etc.) but are not covered by
``Base.metadata.create_all()`` because no ORM model exists for them.

Uses CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS so it is safe
to run on every startup.

TODO: Long-term, these should be converted to proper SQLAlchemy models
and managed via Alembic migrations. This module exists as a transitional
step to keep main.py clean while preserving existing behavior.

MIGRÉ (voir app/models/club.py + alembic/versions/20260822_0001_*) :
clubs, club_memberships — pilote de cette migration, retirées d'ici.

MIGRÉ (voir app/models/survey.py + alembic/versions/20260823_0001_*) :
surveys, survey_questions, survey_responses — retirées d'ici.

MIGRÉ (voir app/models/library.py + alembic/versions/20260827_0001_*) :
library_categories, library_resources, library_borrow_records —
retirées d'ici (colonnes ALTER TABLE ADD COLUMN incluses).
"""
import logging
from sqlalchemy import text

logger = logging.getLogger(__name__)


# fmt: off
_DDL = [
    # ── Inventory ────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS inventory_categories (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        name VARCHAR(255) NOT NULL,
        description VARCHAR(500),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_inventory_categories_tenant_id
        ON inventory_categories(tenant_id)""",

    """CREATE TABLE IF NOT EXISTS inventory_items (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        category_id UUID REFERENCES inventory_categories(id) ON DELETE SET NULL,
        name VARCHAR(255) NOT NULL,
        unit_price NUMERIC(14,2) NOT NULL DEFAULT 0,
        stock_quantity INTEGER NOT NULL DEFAULT 0,
        description TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_inventory_items_tenant_id
        ON inventory_items(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_inventory_items_category_id
        ON inventory_items(category_id)""",

    """CREATE TABLE IF NOT EXISTS inventory_transactions (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        item_id UUID NOT NULL REFERENCES inventory_items(id) ON DELETE CASCADE,
        type VARCHAR(50) NOT NULL,
        quantity INTEGER NOT NULL,
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_inventory_transactions_tenant_id
        ON inventory_transactions(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_inventory_transactions_item_id
        ON inventory_transactions(item_id)""",

    """CREATE TABLE IF NOT EXISTS orders (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        total_amount NUMERIC(14,2) NOT NULL,
        payment_method VARCHAR(100) NOT NULL,
        status VARCHAR(50) NOT NULL DEFAULT 'COMPLETED',
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_orders_tenant_id ON orders(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_orders_student_id ON orders(student_id)""",

    """CREATE TABLE IF NOT EXISTS order_items (
        id UUID PRIMARY KEY,
        order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
        item_id UUID REFERENCES inventory_items(id) ON DELETE SET NULL,
        item_name VARCHAR(255),
        quantity INTEGER NOT NULL,
        unit_price NUMERIC(14,2) NOT NULL,
        total_price NUMERIC(14,2) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_order_items_order_id ON order_items(order_id)""",

    # ── Clubs : MIGRÉ vers Alembic + ORM (app/models/club.py,
    # alembic/versions/20260822_0001_adopt_clubs_tables.py) ────────────────

    # ── Surveys : MIGRÉ vers Alembic + ORM (app/models/survey.py,
    # alembic/versions/20260823_0001_adopt_surveys_tables.py) ──────────────

    # ── Announcements ────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS announcements (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        author_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        content TEXT NOT NULL,
        target_roles JSONB,
        pinned BOOLEAN DEFAULT false,
        published_at TIMESTAMPTZ,
        deleted_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_announcements_tenant_id
        ON announcements(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_announcements_author_id
        ON announcements(author_id)""",

    # ── Conversations & Messaging ────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS conversations (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        type VARCHAR(50) NOT NULL DEFAULT 'DIRECT',
        title VARCHAR(255),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_conversations_tenant_id
        ON conversations(tenant_id)""",

    """CREATE TABLE IF NOT EXISTS conversation_participants (
        id UUID PRIMARY KEY,
        conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        last_read_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_conversation_participants_conversation_id
        ON conversation_participants(conversation_id)""",
    """CREATE INDEX IF NOT EXISTS ix_conversation_participants_user_id
        ON conversation_participants(user_id)""",

    """CREATE TABLE IF NOT EXISTS messages (
        id UUID PRIMARY KEY,
        conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        sender_id UUID REFERENCES users(id) ON DELETE SET NULL,
        content TEXT NOT NULL,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_messages_conversation_id
        ON messages(conversation_id)""",
    """CREATE INDEX IF NOT EXISTS ix_messages_tenant_id ON messages(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_messages_sender_id ON messages(sender_id)""",
    """CREATE INDEX IF NOT EXISTS ix_messages_created_at ON messages(created_at)""",

    """CREATE TABLE IF NOT EXISTS user_message_status (
        id UUID PRIMARY KEY,
        message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        is_read BOOLEAN NOT NULL DEFAULT false,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_user_message_status_message_id
        ON user_message_status(message_id)""",
    """CREATE INDEX IF NOT EXISTS ix_user_message_status_user_id
        ON user_message_status(user_id)""",

    # ── Forums ───────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS student_forums (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        description TEXT,
        category VARCHAR(100),
        is_active BOOLEAN DEFAULT true,
        created_by UUID REFERENCES profiles(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_student_forums_tenant_id
        ON student_forums(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_student_forums_created_by
        ON student_forums(created_by)""",

    """CREATE TABLE IF NOT EXISTS forum_posts (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        forum_id UUID NOT NULL REFERENCES student_forums(id) ON DELETE CASCADE,
        content TEXT NOT NULL,
        author_id UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_forum_posts_tenant_id ON forum_posts(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_forum_posts_forum_id ON forum_posts(forum_id)""",

    # ── School Life ──────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS student_badges (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
        badge_type VARCHAR(100) NOT NULL,
        badge_name VARCHAR(255) NOT NULL,
        description TEXT,
        status VARCHAR(50) NOT NULL DEFAULT 'ACTIVE',
        issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_student_badges_tenant_id
        ON student_badges(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_student_badges_student_id
        ON student_badges(student_id)""",
    # BUG FIX (institutional-readiness audit, 2026-09): aliases.py's
    # create_student_badge/list_student_badges reference icon/classroom_id/
    # awarded_at — none of which exist on this table as migrated. Every
    # call raised UndefinedColumn on real Postgres, meaning awarding a
    # badge has never worked at all. Added additively, same pattern as
    # incidents.assigned_to / exams.name above.
    """ALTER TABLE student_badges ADD COLUMN IF NOT EXISTS icon VARCHAR(50)""",
    """ALTER TABLE student_badges ADD COLUMN IF NOT EXISTS classroom_id UUID REFERENCES classes(id) ON DELETE SET NULL""",
    """ALTER TABLE student_badges ADD COLUMN IF NOT EXISTS awarded_at TIMESTAMPTZ DEFAULT NOW()""",

    """CREATE TABLE IF NOT EXISTS career_event_registrations (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        event_id UUID NOT NULL REFERENCES career_events(id) ON DELETE CASCADE,
        student_id UUID,
        alumni_id UUID,
        registered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_career_event_registrations_tenant_id
        ON career_event_registrations(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_career_event_registrations_event_id
        ON career_event_registrations(event_id)""",

    # ── Alumni ───────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS alumni_document_requests (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        alumni_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        document_type VARCHAR(100) NOT NULL,
        document_description TEXT,
        purpose VARCHAR(500) NOT NULL,
        urgency VARCHAR(50) NOT NULL DEFAULT 'normal',
        delivery_method VARCHAR(50) NOT NULL DEFAULT 'email',
        delivery_address VARCHAR(500),
        status VARCHAR(50) NOT NULL DEFAULT 'pending',
        validation_notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_alumni_document_requests_tenant_id
        ON alumni_document_requests(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_alumni_document_requests_alumni_id
        ON alumni_document_requests(alumni_id)""",

    """CREATE TABLE IF NOT EXISTS alumni_request_history (
        id UUID PRIMARY KEY,
        request_id UUID NOT NULL REFERENCES alumni_document_requests(id) ON DELETE CASCADE,
        action VARCHAR(100) NOT NULL,
        new_status VARCHAR(50),
        performed_by UUID REFERENCES users(id) ON DELETE SET NULL,
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_alumni_request_history_request_id
        ON alumni_request_history(request_id)""",

    """CREATE TABLE IF NOT EXISTS job_offers (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        company_name VARCHAR(255) NOT NULL,
        offer_type VARCHAR(100),
        description TEXT,
        location VARCHAR(255),
        is_remote BOOLEAN DEFAULT false,
        application_deadline TIMESTAMPTZ,
        contact_email VARCHAR(255),
        is_active BOOLEAN DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_job_offers_tenant_id ON job_offers(tenant_id)""",

    """CREATE TABLE IF NOT EXISTS alumni_mentors (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        first_name VARCHAR(255) NOT NULL,
        last_name VARCHAR(255) NOT NULL,
        current_position VARCHAR(255),
        current_company VARCHAR(255),
        bio TEXT,
        expertise_areas JSONB,
        linkedin_url VARCHAR(500),
        is_available BOOLEAN DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_alumni_mentors_tenant_id
        ON alumni_mentors(tenant_id)""",

    """CREATE TABLE IF NOT EXISTS career_events (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        description TEXT,
        event_type VARCHAR(100),
        start_datetime TIMESTAMPTZ NOT NULL,
        end_datetime TIMESTAMPTZ,
        location VARCHAR(255),
        is_online BOOLEAN DEFAULT false,
        is_active BOOLEAN DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_career_events_tenant_id
        ON career_events(tenant_id)""",

    # /admin/teacher-hours (src/pages/admin/TeacherHours.tsx) called
    # GET/POST /hr/teacher-work-hours/ since the page was built, but neither
    # this table nor those endpoints ever existed — a 404 for every role.
    # departments.py's department_teachers endpoint also queries this table
    # directly for a "hours this month" figure and would 500 if it ever ran
    # against a real database; analytics.py's national-scale summary
    # mocks total_teacher_hours/active_teachers to 0 with a comment noting
    # the table doesn't exist. See docs/PERMISSIONS_MATRIX.md.
    """CREATE TABLE IF NOT EXISTS teacher_work_hours (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        subject_id UUID REFERENCES subjects(id) ON DELETE SET NULL,
        -- "classrooms" is a compatibility VIEW over "classes" (see the
        -- CREATE VIEW below) — a FOREIGN KEY cannot reference a view, so
        -- this points at the real table.
        class_id UUID REFERENCES classes(id) ON DELETE SET NULL,
        work_date DATE NOT NULL,
        hours_worked NUMERIC(5,2) NOT NULL,
        description TEXT,
        -- No FK to users(id): matches audit_logs.user_id's own convention
        -- (plain, unconstrained) so this never blocks on an actor whose
        -- identity comes from the JWT rather than a guaranteed-current
        -- users row.
        recorded_by UUID,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_teacher_work_hours_tenant_id
        ON teacher_work_hours(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_teacher_work_hours_teacher_id
        ON teacher_work_hours(teacher_id)""",

    """CREATE TABLE IF NOT EXISTS mentorship_requests (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        mentor_id UUID REFERENCES alumni_mentors(id) ON DELETE SET NULL,
        status VARCHAR(50) NOT NULL DEFAULT 'pending',
        message TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_mentorship_requests_tenant_id
        ON mentorship_requests(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_mentorship_requests_student_id
        ON mentorship_requests(student_id)""",
    """CREATE INDEX IF NOT EXISTS ix_mentorship_requests_mentor_id
        ON mentorship_requests(mentor_id)""",

    """CREATE TABLE IF NOT EXISTS job_applications (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        job_offer_id UUID NOT NULL REFERENCES job_offers(id) ON DELETE CASCADE,
        cover_letter TEXT,
        status VARCHAR(50) NOT NULL DEFAULT 'pending',
        applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_job_applications_tenant_id
        ON job_applications(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_job_applications_student_id
        ON job_applications(student_id)""",
    """CREATE INDEX IF NOT EXISTS ix_job_applications_job_offer_id
        ON job_applications(job_offer_id)""",

    # ── Finance ──────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS fees (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        amount NUMERIC(14,2) NOT NULL,
        is_active BOOLEAN DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_fees_tenant_id ON fees(tenant_id)""",

    # ── School Settings ──────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS school_settings (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        settings JSONB DEFAULT '{}',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_school_settings_tenant_id
        ON school_settings(tenant_id)""",

    # ── Invoices ──────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS invoices (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        invoice_number VARCHAR(100),
        subtotal NUMERIC(14,2) NOT NULL DEFAULT 0,
        tax_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
        discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
        total_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
        paid_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
        currency VARCHAR(10) NOT NULL DEFAULT 'GNF',
        status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
        due_date DATE,
        issue_date DATE,
        description VARCHAR(500),
        items JSONB,
        notes TEXT,
        has_payment_plan BOOLEAN DEFAULT FALSE,
        installments_count INTEGER DEFAULT 1,
        pdf_url VARCHAR(500),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_invoices_tenant_id ON invoices(tenant_id)""",
    # ── Invoices: add missing columns for existing databases ──────────────
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS subtotal NUMERIC(14,2) NOT NULL DEFAULT 0""",
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS tax_amount NUMERIC(14,2) NOT NULL DEFAULT 0""",
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0""",
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS currency VARCHAR(10) NOT NULL DEFAULT 'GNF'""",
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS description VARCHAR(500)""",
    """ALTER TABLE invoices ADD COLUMN IF NOT EXISTS pdf_url VARCHAR(500)""",

    # ── Payment Schedules ──────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS payment_schedules (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        installment_number INTEGER NOT NULL,
        amount NUMERIC(14,2) NOT NULL DEFAULT 0,
        due_date DATE NOT NULL,
        paid_date TIMESTAMPTZ,
        status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_payment_schedules_tenant_id ON payment_schedules(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_payment_schedules_invoice_id ON payment_schedules(invoice_id)""",

    # ── Teacher Assignments ───────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS teacher_assignments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        subject_id UUID REFERENCES subjects(id) ON DELETE SET NULL,
        classroom_id UUID REFERENCES classes(id) ON DELETE SET NULL,
        academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_teacher_assignments_tenant_id ON teacher_assignments(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_teacher_assignments_user_id ON teacher_assignments(user_id)""",

    # ── Homework ──────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS homework (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
        subject_id UUID REFERENCES subjects(id) ON DELETE SET NULL,
        classroom_id UUID REFERENCES classes(id) ON DELETE SET NULL,
        title VARCHAR(500) NOT NULL,
        description TEXT,
        due_date DATE,
        status VARCHAR(50) DEFAULT 'ACTIVE',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_homework_tenant_id ON homework(tenant_id)""",

    # ── Exams ─────────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS exams (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        description TEXT,
        subject_id UUID REFERENCES subjects(id) ON DELETE SET NULL,
        classroom_id UUID REFERENCES classes(id) ON DELETE SET NULL,
        academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
        exam_date DATE,
        max_score FLOAT DEFAULT 20,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_exams_tenant_id ON exams(tenant_id)""",

    # ── Incidents ─────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS incidents (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        reported_by UUID REFERENCES users(id) ON DELETE SET NULL,
        incident_type VARCHAR(100),
        description TEXT,
        severity VARCHAR(50) DEFAULT 'LOW',
        status VARCHAR(50) DEFAULT 'OPEN',
        incident_date DATE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_incidents_tenant_id ON incidents(tenant_id)""",

    # ── Audit Logs — add missing columns (severity, user_agent) ──────────
    """ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS severity VARCHAR(20) DEFAULT 'INFO'""",
    """CREATE INDEX IF NOT EXISTS ix_audit_logs_severity ON audit_logs(severity)""",
    """ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS user_agent TEXT""",

    # ── Student Risk Scores ───────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS student_risk_scores (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE CASCADE,
        risk_level VARCHAR(50) DEFAULT 'LOW',
        risk_score FLOAT DEFAULT 0,
        factors JSONB,
        calculated_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_student_risk_scores_tenant_id ON student_risk_scores(tenant_id)""",

    # ── Appointment Slots ──────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS appointment_slots (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
        date DATE NOT NULL,
        start_time TIME NOT NULL,
        end_time TIME NOT NULL,
        max_appointments INTEGER DEFAULT 1,
        location VARCHAR(255),
        is_active BOOLEAN DEFAULT true,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_appointment_slots_tenant_id ON appointment_slots(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_appointment_slots_teacher_id ON appointment_slots(teacher_id)""",

    # ── Appointments (Parent-Teacher) ──────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS appointments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        parent_id UUID REFERENCES users(id) ON DELETE CASCADE,
        teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
        student_id UUID REFERENCES students(id) ON DELETE CASCADE,
        appointment_date DATE NOT NULL,
        appointment_time TIME,
        slot_id UUID REFERENCES appointment_slots(id) ON DELETE SET NULL,
        notes TEXT,
        status VARCHAR(50) DEFAULT 'REQUESTED',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_appointments_tenant_id ON appointments(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_appointments_parent_id ON appointments(parent_id)""",
    # Composite for list_teacher_appointments()'s ORDER BY appointment_date —
    # runtime-only table, see the incidents comment above for why this lives
    # here rather than in the 20260724_0001 migration.
    """CREATE INDEX IF NOT EXISTS ix_appointments_tenant_date ON appointments (tenant_id, appointment_date)""",

    # ── Bookable Resources & Bookings (/admin/bookings) ─────────────────────
    # src/pages/admin/Bookings.tsx (rooms/equipment/appointment-slot
    # reservation calendar) called GET/POST /school-life/bookable-resources/
    # and /school-life/bookings/ since it was built, but neither the
    # endpoints nor these tables ever existed — a 404 for every role. Same
    # bug class and same fix pattern as teacher_work_hours above. class_id
    # in teacher_work_hours had to reference the real "classes" table rather
    # than the "classrooms" compatibility view (a FOREIGN KEY cannot target
    # a view) — not applicable here since a booking's location is free text,
    # not a classroom reference.
    """CREATE TABLE IF NOT EXISTS bookable_resources (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        resource_type VARCHAR(50) NOT NULL DEFAULT 'room',
        location VARCHAR(255),
        capacity INTEGER,
        requires_approval BOOLEAN NOT NULL DEFAULT false,
        is_active BOOLEAN NOT NULL DEFAULT true,
        available_days INTEGER[],
        available_start_time TIME NOT NULL DEFAULT '08:00',
        available_end_time TIME NOT NULL DEFAULT '18:00',
        min_duration_minutes INTEGER NOT NULL DEFAULT 30,
        max_duration_minutes INTEGER NOT NULL DEFAULT 480,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_bookable_resources_tenant_id ON bookable_resources(tenant_id)""",

    """CREATE TABLE IF NOT EXISTS bookings (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        resource_id UUID NOT NULL REFERENCES bookable_resources(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title VARCHAR(500) NOT NULL,
        description TEXT,
        start_time TIMESTAMPTZ NOT NULL,
        end_time TIMESTAMPTZ NOT NULL,
        status VARCHAR(50) NOT NULL DEFAULT 'pending',
        approved_by UUID,
        approved_at TIMESTAMPTZ,
        rejection_reason TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_bookings_tenant_id ON bookings(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_bookings_resource_id ON bookings(resource_id)""",
    """CREATE INDEX IF NOT EXISTS ix_bookings_resource_time ON bookings(resource_id, start_time, end_time)""",

    # ── Check-In Sessions ──────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS check_in_sessions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
        classroom_id UUID REFERENCES classes(id) ON DELETE SET NULL,
        session_date DATE NOT NULL DEFAULT CURRENT_DATE,
        status VARCHAR(50) DEFAULT 'ACTIVE',
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_check_in_sessions_tenant_id ON check_in_sessions(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_check_in_sessions_teacher_id ON check_in_sessions(teacher_id)""",

    # Permissions audit (2026-09): ClassSessionAttendance.tsx (the TEACHER
    # "Badges" QR check-in page) has always posted/expected subject_id,
    # start_time and end_time on a session — those columns never existed,
    # so every start_session/end_session call 404'd/500'd from day one.
    """ALTER TABLE check_in_sessions ADD COLUMN IF NOT EXISTS subject_id UUID REFERENCES subjects(id) ON DELETE SET NULL""",
    """ALTER TABLE check_in_sessions ADD COLUMN IF NOT EXISTS start_time TIME""",
    """ALTER TABLE check_in_sessions ADD COLUMN IF NOT EXISTS end_time TIME""",

    # ── Check-In Assignments ───────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS check_in_assignments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID REFERENCES students(id) ON DELETE SET NULL,
        session_id UUID REFERENCES check_in_sessions(id) ON DELETE CASCADE,
        status VARCHAR(50) DEFAULT 'PENDING',
        mood VARCHAR(50),
        notes TEXT,
        checked_in_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_check_in_assignments_tenant_id ON check_in_assignments(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_check_in_assignments_session_id ON check_in_assignments(session_id)""",

    # ── Webhooks ──────────────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS webhooks (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        url TEXT NOT NULL,
        events TEXT[] NOT NULL DEFAULT '{}',
        description VARCHAR(500),
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        secret TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_webhooks_tenant_id ON webhooks(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_webhooks_tenant_active ON webhooks(tenant_id, is_active)""",

    # ── Achievement Definitions (Gamification) ────────────────────────────
    """CREATE TABLE IF NOT EXISTS achievement_definitions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        name VARCHAR(200) NOT NULL,
        description TEXT,
        icon VARCHAR(100),
        category VARCHAR(50) DEFAULT 'general',
        points_value INTEGER NOT NULL DEFAULT 10,
        trigger_type VARCHAR(50) DEFAULT 'manual',
        trigger_threshold INTEGER DEFAULT 1,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_achieve_def_tenant ON achievement_definitions(tenant_id)""",
    """CREATE TABLE IF NOT EXISTS student_achievements (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID NOT NULL REFERENCES users(id),
        achievement_id UUID NOT NULL REFERENCES achievement_definitions(id) ON DELETE CASCADE,
        earned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        awarded_by UUID REFERENCES users(id),
        UNIQUE(student_id, achievement_id)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_student_achieve_tenant ON student_achievements(tenant_id)""",

    # ── Data Quality Anomalies ────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS data_quality_anomalies (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        category VARCHAR(50) NOT NULL DEFAULT 'data',
        severity VARCHAR(20) NOT NULL DEFAULT 'medium',
        title VARCHAR(200) NOT NULL,
        description TEXT,
        resource_type VARCHAR(100),
        resource_id UUID,
        affected_count INTEGER NOT NULL DEFAULT 0,
        is_resolved BOOLEAN NOT NULL DEFAULT FALSE,
        resolved_by UUID REFERENCES users(id),
        resolved_at TIMESTAMPTZ,
        detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_dq_tenant ON data_quality_anomalies(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_dq_tenant_resolved ON data_quality_anomalies(tenant_id, is_resolved)""",

    # ── E-Learning Courses ────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS elearning_courses (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        title VARCHAR(200) NOT NULL,
        description TEXT,
        subject_id UUID REFERENCES subjects(id),
        level_id UUID REFERENCES levels(id),
        teacher_id UUID REFERENCES users(id),
        status VARCHAR(20) NOT NULL DEFAULT 'draft',
        is_published BOOLEAN NOT NULL DEFAULT FALSE,
        thumbnail_url TEXT,
        duration_hours NUMERIC(5,1),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_elearning_courses_tenant ON elearning_courses(tenant_id)""",
    """CREATE TABLE IF NOT EXISTS elearning_modules (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        course_id UUID NOT NULL REFERENCES elearning_courses(id) ON DELETE CASCADE,
        title VARCHAR(200) NOT NULL,
        description TEXT,
        order_index INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS elearning_enrollments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        course_id UUID NOT NULL REFERENCES elearning_courses(id) ON DELETE CASCADE,
        student_id UUID NOT NULL REFERENCES users(id),
        enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        progress_pct INTEGER NOT NULL DEFAULT 0,
        completed_at TIMESTAMPTZ,
        UNIQUE(course_id, student_id)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_elearning_enroll_course ON elearning_enrollments(course_id)""",

    # ── Shared Notes (collaboration) ──────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS shared_notes (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL,
        author_id UUID REFERENCES users(id),
        title VARCHAR(200) NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        visibility VARCHAR(20) NOT NULL DEFAULT 'class',
        is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
        view_count INTEGER NOT NULL DEFAULT 0,
        tags TEXT[] DEFAULT '{}',
        classroom_id UUID,
        subject_id UUID REFERENCES subjects(id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_shared_notes_tenant ON shared_notes(tenant_id)""",
    """CREATE TABLE IF NOT EXISTS shared_note_likes (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        note_id UUID NOT NULL REFERENCES shared_notes(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE(note_id, user_id)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_shared_note_likes_note ON shared_note_likes(note_id)""",
    """CREATE TABLE IF NOT EXISTS shared_note_comments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        note_id UUID NOT NULL REFERENCES shared_notes(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id),
        content TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_shared_note_comments_note ON shared_note_comments(note_id)""",

    # ── Grade History (audit trail for grade changes) ─────────────────────
    """CREATE TABLE IF NOT EXISTS grade_history (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL,
        grade_id UUID NOT NULL,
        user_id UUID REFERENCES users(id),
        old_score NUMERIC(5,2),
        new_score NUMERIC(5,2),
        old_comment TEXT,
        new_comment TEXT,
        change_reason TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_grade_history_grade ON grade_history(grade_id)""",

    # ── Consent records (RGPD) ────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS user_consents (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID,
        user_id UUID NOT NULL REFERENCES users(id),
        consent_type VARCHAR(50) NOT NULL,
        consent_given BOOLEAN NOT NULL DEFAULT FALSE,
        consent_version VARCHAR(20) NOT NULL DEFAULT '1.0',
        ip_address VARCHAR(45),
        user_agent TEXT,
        details JSONB,
        withdrawal_date TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_user_consents_user ON user_consents(user_id)""",

    # ── Course discussions ────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS course_discussions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL,
        course_id UUID NOT NULL REFERENCES elearning_courses(id) ON DELETE CASCADE,
        user_id UUID REFERENCES users(id),
        content TEXT NOT NULL,
        parent_id UUID REFERENCES course_discussions(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_course_discussions_course ON course_discussions(course_id)""",

    # ── Trusted devices (2FA bypass) ──────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS trusted_devices (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        device_name VARCHAR(200),
        device_fingerprint TEXT NOT NULL,
        expires_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE(user_id, device_fingerprint)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_trusted_devices_user ON trusted_devices(user_id)""",

    # ── Point transactions (gamification) ────────────────────────────────
    """CREATE TABLE IF NOT EXISTS point_transactions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        points INTEGER NOT NULL DEFAULT 0,
        reason TEXT,
        category VARCHAR(100) DEFAULT 'manual',
        reference_id UUID,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_point_transactions_tenant ON point_transactions(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_point_transactions_student ON point_transactions(student_id)""",

    # ── Gamification rules ───────────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS gamification_rules (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        event_type VARCHAR(100) NOT NULL,
        conditions JSONB DEFAULT '{}',
        reward_type VARCHAR(50) DEFAULT 'POINTS',
        reward_value INTEGER,
        reward_badge_id UUID,
        is_active BOOLEAN DEFAULT TRUE,
        priority INTEGER DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_gamification_rules_tenant ON gamification_rules(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_gamification_rules_event ON gamification_rules(event_type)""",

    # ── Gamification event logs ───────────────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS gamification_event_logs (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        event_type VARCHAR(100) NOT NULL,
        event_id UUID,
        student_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        rules_applied JSONB DEFAULT '[]',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_gamification_event_logs_tenant ON gamification_event_logs(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_gamification_event_logs_student ON gamification_event_logs(student_id)""",

    # ── Quiz questions (e-learning) ───────────────────────────────────────
    """CREATE TABLE IF NOT EXISTS quiz_questions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        quiz_id UUID NOT NULL,
        question_text TEXT NOT NULL,
        question_type VARCHAR(50) DEFAULT 'single_choice',
        options JSONB,
        correct_answer TEXT,
        points INTEGER DEFAULT 1,
        order_index INTEGER DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ
    )""",
    """CREATE INDEX IF NOT EXISTS ix_quiz_questions_tenant ON quiz_questions(tenant_id)""",
    """CREATE INDEX IF NOT EXISTS ix_quiz_questions_quiz ON quiz_questions(quiz_id)""",

    # ── Tenant-scoped unique constraints ──────────────────────────────────
    """DO $$ BEGIN
        ALTER TABLE subjects ADD CONSTRAINT uq_subjects_tenant_name UNIQUE (tenant_id, name);
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    """DO $$ BEGIN
        ALTER TABLE departments ADD CONSTRAINT uq_departments_tenant_name UNIQUE (tenant_id, name);
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    """DO $$ BEGIN
        ALTER TABLE levels ADD CONSTRAINT uq_levels_tenant_name UNIQUE (tenant_id, name);
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    # ── Rendus de devoirs (utilisé par /homework-submissions/) ────────────────
    """CREATE TABLE IF NOT EXISTS homework_submissions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        homework_id UUID NOT NULL,
        student_id UUID NOT NULL,
        content TEXT,
        grade NUMERIC(5,2),
        feedback TEXT,
        graded_at TIMESTAMPTZ,
        graded_by UUID,
        submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_homework_submissions_tenant ON homework_submissions (tenant_id, homework_id)""",
    # ── Incidents : la table des migrations est plus pauvre que le module —
    # ajout additif des colonnes attendues (title, occurred_at, location,
    # resolved_by, resolution, action_taken, notes)
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS title VARCHAR(255)""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS occurred_at TIMESTAMPTZ DEFAULT NOW()""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS location VARCHAR(255)""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS resolved_by UUID""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS resolution TEXT""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS action_taken TEXT""",
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS notes TEXT""",
    # BUG FIX (institutional-readiness audit, 2026-09): assigned_to was
    # referenced by assign_incident() (operational/incidents.py) but never
    # existed on this table at all — every call raised UndefinedColumn on
    # real Postgres, meaning incident assignment has never worked.
    """ALTER TABLE incidents ADD COLUMN IF NOT EXISTS assigned_to UUID""",
    # BUG FIX (institutional-readiness audit, 2026-09): the department
    # portal's create_exam/update_exam/list_department_exams
    # (operational/departments.py) reference name/department_id/class_id/
    # term_id/room_name/status/start_time/end_time/created_by — none of
    # which exist on this table as migrated (it only has title/subject_id/
    # classroom_id/academic_year_id/exam_date/max_score). Every call to
    # the department exam CRUD raised UndefinedColumn on real Postgres,
    # meaning it has never worked at all. Added additively, same pattern
    # as incidents.assigned_to above.
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS name VARCHAR(500)""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS department_id UUID REFERENCES departments(id) ON DELETE SET NULL""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS class_id UUID REFERENCES classes(id) ON DELETE SET NULL""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS term_id UUID REFERENCES terms(id) ON DELETE SET NULL""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS room_name VARCHAR(255)""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS status VARCHAR(50) DEFAULT 'scheduled'""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS start_time TIME""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS end_time TIME""",
    """ALTER TABLE exams ADD COLUMN IF NOT EXISTS created_by UUID REFERENCES users(id) ON DELETE SET NULL""",
    """CREATE INDEX IF NOT EXISTS ix_exams_department_id ON exams(department_id)""",
    # Composite (tenant_id, occurred_at) for list_incidents()'s
    # WHERE tenant_id = :tid ORDER BY occurred_at DESC LIMIT :limit — this
    # table only exists at runtime (created above, not by an Alembic
    # migration), so 20260724_0001's migration-time creation attempt is a
    # no-op for it; added here instead so it's never missing.
    """CREATE INDEX IF NOT EXISTS ix_incidents_tenant_occurred ON incidents (tenant_id, occurred_at)""",
    # ── Membres de département (portail département) ──────────────────────────
    """CREATE TABLE IF NOT EXISTS department_members (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        department_id UUID NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        role VARCHAR(50) DEFAULT 'MEMBER',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (department_id, user_id)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_department_members_tenant ON department_members (tenant_id, user_id)""",

    # ── Défaut UUID manquant sur 30 tables (id UUID PRIMARY KEY sans DEFAULT)
    # — cause racine de multiples 500 "NotNullViolation ... column id" sur
    # tout INSERT brut qui omet id. Fix générique plutôt que correctif par table.
    """ALTER TABLE inventory_categories ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE inventory_items ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE inventory_transactions ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE orders ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE order_items ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE announcements ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE conversations ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE conversation_participants ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE messages ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE user_message_status ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE student_forums ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE forum_posts ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE student_badges ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE career_event_registrations ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE alumni_document_requests ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE alumni_request_history ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE job_offers ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE alumni_mentors ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE career_events ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE mentorship_requests ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE job_applications ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE fees ALTER COLUMN id SET DEFAULT gen_random_uuid()""",
    """ALTER TABLE school_settings ALTER COLUMN id SET DEFAULT gen_random_uuid()""",

    # ── FK cassées vers "profiles" (table jamais peuplée, 0 ligne) ────────────
    # student_forums.created_by référençait profiles(id) au lieu de
    # users(id) -> ForeignKeyViolation systématique dès qu'on essayait d'y
    # mettre un vrai utilisateur.
    # (clubs.advisor_id et surveys.created_by avaient le même correctif
    # ici ; ces blocs ont migré dans alembic/versions/
    # 20260822_0001_adopt_clubs_tables.py et
    # 20260823_0001_adopt_surveys_tables.py avec le reste de leurs
    # schémas respectifs.)
    """DO $$ BEGIN
        ALTER TABLE student_forums DROP CONSTRAINT IF EXISTS student_forums_created_by_fkey;
        ALTER TABLE student_forums ADD CONSTRAINT student_forums_created_by_fkey
            FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL;
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    # ── RLS sur les nouvelles tables opérationnelles (le health check exige
    # une policy tenant sur TOUTE table portant tenant_id) ──────────────────
    # library_borrow_records : MIGRÉ (voir app/models/library.py +
    # alembic/versions/20260827_0001_adopt_library_tables.py). Ses policies
    # RLS explicites ne sont plus nécessaires ici : _sweep_operational_rls()
    # ci-dessous détecte génériquement toute table avec tenant_id et lui
    # applique RLS + policy d'isolation si absente.
    """ALTER TABLE homework_submissions ENABLE ROW LEVEL SECURITY""",
    """ALTER TABLE homework_submissions FORCE ROW LEVEL SECURITY""",
    """DO $$ BEGIN
        DROP POLICY IF EXISTS "tenant_isolation_homework_submissions" ON homework_submissions;
        CREATE POLICY "tenant_isolation_homework_submissions" ON homework_submissions
        AS PERMISSIVE FOR ALL TO PUBLIC
        USING (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''))
        WITH CHECK (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''));
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    """DO $$ BEGIN
        DROP POLICY IF EXISTS "superadmin_bypass_homework_submissions" ON homework_submissions;
        CREATE POLICY "superadmin_bypass_homework_submissions" ON homework_submissions
        AS PERMISSIVE FOR ALL TO PUBLIC
        USING (COALESCE(current_setting('app.is_superadmin', true), 'false') = 'true');
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    """ALTER TABLE department_members ENABLE ROW LEVEL SECURITY""",
    """ALTER TABLE department_members FORCE ROW LEVEL SECURITY""",
    """DO $$ BEGIN
        DROP POLICY IF EXISTS "tenant_isolation_department_members" ON department_members;
        CREATE POLICY "tenant_isolation_department_members" ON department_members
        AS PERMISSIVE FOR ALL TO PUBLIC
        USING (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''))
        WITH CHECK (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''));
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    """DO $$ BEGIN
        DROP POLICY IF EXISTS "superadmin_bypass_department_members" ON department_members;
        CREATE POLICY "superadmin_bypass_department_members" ON department_members
        AS PERMISSIVE FOR ALL TO PUBLIC
        USING (COALESCE(current_setting('app.is_superadmin', true), 'false') = 'true');
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",
    # ── Vue de compatibilité : beaucoup de SQL brut référence "classrooms"
    # alors que la table réelle s'appelle "classes". La vue (auto-updatable)
    # répare d'un coup tous ces chemins sans toucher aux 19 requêtes.
    """DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_class WHERE relname = 'classrooms') THEN
            CREATE VIEW classrooms AS SELECT * FROM classes;
        END IF;
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",

    # ── Colonnes manquantes sur job_offers/career_events/alumni_mentors ───────
    # Les formulaires admin (Careers.tsx, AlumniMentorDialog.tsx) collectent
    # ces champs depuis toujours, mais les CREATE TABLE d'origine ne les
    # avaient jamais définis -> aucun endpoint d'écriture ne pouvait exister
    # sans échouer sur UndefinedColumn.
    """ALTER TABLE job_offers ADD COLUMN IF NOT EXISTS requirements TEXT""",
    """ALTER TABLE job_offers ADD COLUMN IF NOT EXISTS salary_range VARCHAR(100)""",
    """ALTER TABLE job_offers ADD COLUMN IF NOT EXISTS start_date DATE""",
    """ALTER TABLE job_offers ADD COLUMN IF NOT EXISTS end_date DATE""",
    """ALTER TABLE job_offers ADD COLUMN IF NOT EXISTS external_url VARCHAR(500)""",

    """ALTER TABLE career_events ADD COLUMN IF NOT EXISTS meeting_url VARCHAR(500)""",
    """ALTER TABLE career_events ADD COLUMN IF NOT EXISTS max_participants INTEGER""",
    """ALTER TABLE career_events ADD COLUMN IF NOT EXISTS registration_deadline TIMESTAMPTZ""",

    """ALTER TABLE alumni_mentors ADD COLUMN IF NOT EXISTS email VARCHAR(255)""",
    """ALTER TABLE alumni_mentors ADD COLUMN IF NOT EXISTS phone VARCHAR(50)""",
    """ALTER TABLE alumni_mentors ADD COLUMN IF NOT EXISTS graduation_year INTEGER""",
    """ALTER TABLE alumni_mentors ADD COLUMN IF NOT EXISTS industry VARCHAR(255)""",
    """ALTER TABLE alumni_mentors ADD COLUMN IF NOT EXISTS max_mentees INTEGER DEFAULT 3""",

    # ── message_reactions ──────────────────────────────────────────────────
    # MessageReactions.tsx (messagerie interne) appelle
    # GET/POST/DELETE /communication/messages/{id}/reactions/ depuis toujours,
    # mais ni la table ni les endpoints n'ont jamais existé -> 404 systématique
    # sur chaque message affiché.
    """CREATE TABLE IF NOT EXISTS message_reactions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        emoji VARCHAR(16) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (message_id, user_id, emoji)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_message_reactions_message_id ON message_reactions(message_id)""",
    """DO $$ BEGIN
        ALTER TABLE message_reactions ENABLE ROW LEVEL SECURITY;
        ALTER TABLE message_reactions FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation_message_reactions ON message_reactions
            USING (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''))
            WITH CHECK (tenant_id::text = COALESCE(current_setting('app.current_tenant_id', true), ''));
        CREATE POLICY superadmin_bypass_message_reactions ON message_reactions
            USING (COALESCE(current_setting('app.is_superadmin', true), 'false') = 'true');
    EXCEPTION WHEN OTHERS THEN NULL;
    END $$""",

    # ── Department Alerts ────────────────────────────────────────────────────
    # DEPARTMENT_HEAD's "Historique Alertes" page (department-portal audit,
    # 2026-09): a persisted record of each low-attendance email alert a
    # department head has sent themselves from the Reports page.
    """CREATE TABLE IF NOT EXISTS department_alerts (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        department_id UUID NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
        sent_by UUID REFERENCES users(id) ON DELETE SET NULL,
        alert_type VARCHAR(50) NOT NULL DEFAULT 'manual',
        period_label VARCHAR(200),
        alerts_data JSONB,
        email_sent BOOLEAN NOT NULL DEFAULT false,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """CREATE INDEX IF NOT EXISTS ix_department_alerts_department_id ON department_alerts(department_id)""",
    """CREATE INDEX IF NOT EXISTS ix_department_alerts_tenant_id ON department_alerts(tenant_id)""",
]
# fmt: on


_TENANT_SETTING = "app.current_tenant_id"


def _sweep_operational_rls(conn) -> None:
    """Force RLS on every tenant_id table this module creates, generically.

    Individual DDL entries above sometimes hand-roll their own RLS/policy
    statements, but that pattern is easy to forget for a new table — this is
    exactly how 24 operational tables (homework, exams, webhooks, gamification,
    etc.) ended up unprotected on a fresh database despite Alembic's own
    catch-all RLS migration, since that migration only sees tables that exist
    *during* `alembic upgrade head`, which runs before this module ever
    executes. Discover-and-fix here instead of relying on every future DDL
    block to remember its own RLS statements.
    """
    quote = conn.dialect.identifier_preparer.quote
    tables = conn.execute(
        text(
            """
            SELECT cls.relname
            FROM pg_class cls
            JOIN pg_namespace ns ON ns.oid = cls.relnamespace
            WHERE ns.nspname = 'public'
              AND cls.relkind IN ('r', 'p')
              AND EXISTS (
                  SELECT 1 FROM pg_attribute attr
                  WHERE attr.attrelid = cls.oid
                    AND attr.attname = 'tenant_id'
                    AND NOT attr.attisdropped
              )
            """
        )
    ).scalars()

    for table_name in tables:
        qualified_table = f"{quote('public')}.{quote(table_name)}"
        try:
            conn.execute(text(f"ALTER TABLE {qualified_table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {qualified_table} FORCE ROW LEVEL SECURITY"))

            has_policy = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM pg_policy pol
                        JOIN pg_class cls ON cls.oid = pol.polrelid
                        JOIN pg_namespace ns ON ns.oid = cls.relnamespace
                        WHERE ns.nspname = 'public' AND cls.relname = :table_name
                          AND (
                              COALESCE(pg_get_expr(pol.polqual, pol.polrelid), '') LIKE :setting
                              OR COALESCE(pg_get_expr(pol.polwithcheck, pol.polrelid), '') LIKE :setting
                          )
                    )
                    """
                ),
                {"table_name": table_name, "setting": f"%{_TENANT_SETTING}%"},
            ).scalar()

            if not has_policy:
                policy = quote(f"tenant_isolation_{table_name}")
                tenant_expr = (
                    "tenant_id::text = COALESCE("
                    f"current_setting('{_TENANT_SETTING}', true), '')"
                )
                conn.execute(
                    text(
                        f"CREATE POLICY {policy} ON {qualified_table} "
                        "AS PERMISSIVE FOR ALL TO PUBLIC "
                        f"USING ({tenant_expr}) WITH CHECK ({tenant_expr})"
                    )
                )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.warning("RLS sweep skipped for %s: %s", table_name, exc)


def ensure_operational_tables(engine) -> None:
    """Execute all operational DDL statements.

    Each statement runs in its own transaction so a single failure
    (e.g. table already exists with a different schema) does not
    block subsequent statements.
    """
    with engine.connect() as conn:
        for stmt in _DDL:
            try:
                conn.execute(text(stmt))
                conn.commit()
            except Exception as exc:
                conn.rollback()
                logger.warning("Operational DDL skipped: %s (%s)", stmt[:80], exc)

        _sweep_operational_rls(conn)
