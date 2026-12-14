from typing import Optional, List, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from uuid import UUID
from datetime import date, datetime

from app.schemas.date_order import check_date_order

# --- Academic Year ---
class AcademicYearBase(BaseModel):
    name: str
    code: str
    start_date: date
    end_date: date
    is_current: bool = False

class AcademicYearCreate(AcademicYearBase):
    _dates = model_validator(mode="after")(check_date_order)

class AcademicYearUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_current: Optional[bool] = None

    _dates = model_validator(mode="after")(check_date_order)

class AcademicYear(AcademicYearBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Term ---
class AcademicYearRef(BaseModel):
    name: str

class TermBase(BaseModel):
    academic_year_id: UUID
    name: str
    start_date: date
    end_date: date
    sequence_number: int = 1
    is_active: bool = False

class TermCreate(TermBase):
    _dates = model_validator(mode="after")(check_date_order)

class TermUpdate(BaseModel):
    name: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    sequence_number: Optional[int] = None
    is_active: Optional[bool] = None

    _dates = model_validator(mode="after")(check_date_order)

class Term(TermBase):
    id: UUID
    tenant_id: UUID
    academic_year: Optional[AcademicYearRef] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Campus ---
class CampusBase(BaseModel):
    name: str
    address: Optional[str] = None
    phone: Optional[str] = None
    is_main: bool = False

class CampusCreate(CampusBase):
    pass

class CampusUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    is_main: Optional[bool] = None

class Campus(CampusBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Level ---
class LevelBase(BaseModel):
    name: str
    code: Optional[str] = None
    label: Optional[str] = None
    order_index: int = 0

class LevelCreate(LevelBase):
    pass

class LevelUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    label: Optional[str] = None
    order_index: Optional[int] = None

class Level(LevelBase):
    id: UUID
    tenant_id: UUID
    cycle_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Subject ---
class SubjectBase(BaseModel):
    name: str
    code: Optional[str] = None
    coefficient: float = 1.0
    ects: float = 0
    cm_hours: int = 0
    td_hours: int = 0
    tp_hours: int = 0
    description: Optional[str] = None
    semester_id: Optional[UUID] = None
    teaching_unit_id: Optional[UUID] = None

class SubjectCreate(SubjectBase):
    department_ids: Optional[List[UUID]] = None
    level_ids: Optional[List[UUID]] = None
    prerequisite_subject_ids: Optional[List[UUID]] = None

class SubjectUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    coefficient: Optional[float] = None
    ects: Optional[float] = None
    cm_hours: Optional[int] = None
    td_hours: Optional[int] = None
    tp_hours: Optional[int] = None
    description: Optional[str] = None
    semester_id: Optional[UUID] = None
    teaching_unit_id: Optional[UUID] = None
    department_ids: Optional[List[UUID]] = None
    level_ids: Optional[List[UUID]] = None
    prerequisite_subject_ids: Optional[List[UUID]] = None

class Subject(SubjectBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Faculty ---
class FacultyBase(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None
    dean_id: Optional[UUID] = None

class FacultyCreate(FacultyBase):
    pass

class FacultyUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None
    dean_id: Optional[UUID] = None

class Faculty(FacultyBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Department ---
class DepartmentBase(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None
    head_id: Optional[UUID] = None
    faculty_id: Optional[UUID] = None

class DepartmentCreate(DepartmentBase):
    pass

class DepartmentUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None
    head_id: Optional[UUID] = None
    faculty_id: Optional[UUID] = None

class Department(DepartmentBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Semester ---
class SemesterBase(BaseModel):
    academic_year_id: UUID
    name: str
    number: int = 1
    start_date: date
    end_date: date
    is_active: bool = False
    credits_required_to_advance: Optional[float] = None

class SemesterCreate(SemesterBase):
    _dates = model_validator(mode="after")(check_date_order)

class SemesterUpdate(BaseModel):
    name: Optional[str] = None
    number: Optional[int] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_active: Optional[bool] = None
    credits_required_to_advance: Optional[float] = None

    _dates = model_validator(mode="after")(check_date_order)

class Semester(SemesterBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Teaching unit (UE); subjects attached to it are its ECUEs ---
class TeachingUnitBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semester_id: UUID
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=255)
    ects: float = Field(default=0, ge=0)
    is_active: bool = True

class TeachingUnitCreate(TeachingUnitBase):
    pass

class TeachingUnitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1, strict=True)
    semester_id: Optional[UUID] = None
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    ects: Optional[float] = Field(default=None, ge=0)
    is_active: Optional[bool] = None

class TeachingUnit(TeachingUnitBase):
    id: UUID
    tenant_id: UUID
    revision: int
    assigned_ects: float = 0
    ects_consistent: bool = False
    subject_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class LmdValidationRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intra_ue_compensation_enabled: StrictBool = False
    semester_compensation_enabled: StrictBool = False
    semester_pass_grade: float = Field(default=10, gt=0, le=20)
    minimum_compensable_ue_grade: float = Field(default=5, ge=0, le=20)
    require_all_ecues_graded: StrictBool = True

class LmdValidationRulesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, strict=True)
    rules: LmdValidationRules

# --- LMD examination / retake sessions ---
class ExamSessionBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semester_id: UUID
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=255)
    session_type: Literal["REGULAR", "RETAKE"] = "REGULAR"
    sequence: int = Field(default=1, ge=1)
    starts_on: date
    ends_on: date
    selection_policy: Literal["BEST", "LATEST"] = "BEST"

class ExamSessionCreate(ExamSessionBase):
    pass

class ExamSessionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1, strict=True)
    semester_id: Optional[UUID] = None
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    session_type: Optional[Literal["REGULAR", "RETAKE"]] = None
    sequence: Optional[int] = Field(default=None, ge=1)
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    status: Optional[Literal["OPEN", "CLOSED"]] = None
    selection_policy: Optional[Literal["BEST", "LATEST"]] = None

class ExamSession(ExamSessionBase):
    id: UUID
    tenant_id: UUID
    status: Literal["DRAFT", "OPEN", "CLOSED"]
    revision: int
    assessment_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Program ---
class ProgramBase(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None

class ProgramCreate(ProgramBase):
    pass

class ProgramUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None

class Program(ProgramBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Room ---
class RoomBase(BaseModel):
    name: str
    capacity: Optional[int] = None
    campus_id: Optional[UUID] = None

class RoomCreate(RoomBase):
    pass

class RoomUpdate(BaseModel):
    name: Optional[str] = None
    capacity: Optional[int] = None
    campus_id: Optional[UUID] = None

class Room(RoomBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Subject Preferred Room ---
class SubjectPreferredRoomBase(BaseModel):
    subject_id: UUID
    room_id: UUID

class SubjectPreferredRoomCreate(SubjectPreferredRoomBase):
    pass

class SubjectPreferredRoom(SubjectPreferredRoomBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime
    room: Optional[Room] = None

    model_config = ConfigDict(from_attributes=True)

# --- Classroom (Classes) ---
class ClassroomBase(BaseModel):
    name: str
    capacity: Optional[int] = None
    level_id: Optional[UUID] = None
    campus_id: Optional[UUID] = None
    program_id: Optional[UUID] = None
    academic_year_id: Optional[UUID] = None
    main_room_id: Optional[UUID] = None

class ClassroomCreate(ClassroomBase):
    department_ids: Optional[List[UUID]] = None

class ClassroomUpdate(BaseModel):
    name: Optional[str] = None
    capacity: Optional[int] = None
    level_id: Optional[UUID] = None
    campus_id: Optional[UUID] = None
    program_id: Optional[UUID] = None
    academic_year_id: Optional[UUID] = None
    main_room_id: Optional[UUID] = None
    department_ids: Optional[List[UUID]] = None

class Classroom(ClassroomBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# --- Enrollment ---
class EnrollmentStudentBrief(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    registration_number: str

    model_config = ConfigDict(from_attributes=True)

class EnrollmentBase(BaseModel):
    student_id: UUID
    class_id: UUID
    academic_year_id: UUID
    enrollment_date: Optional[date] = None
    status: str = "ACTIVE"

class EnrollmentCreate(EnrollmentBase):
    pass

class EnrollmentUpdate(BaseModel):
    class_id: Optional[UUID] = None
    academic_year_id: Optional[UUID] = None
    enrollment_date: Optional[date] = None
    status: Optional[str] = None

class Enrollment(EnrollmentBase):
    id: UUID
    tenant_id: UUID
    created_at: datetime
    updated_at: datetime
    student: Optional[EnrollmentStudentBrief] = None

    model_config = ConfigDict(from_attributes=True)
