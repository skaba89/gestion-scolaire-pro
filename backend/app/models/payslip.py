from sqlalchemy import Column, String, Integer, Date, ForeignKey
from sqlalchemy.orm import relationship
from app.models.base import Base, GUID, TimestampMixin, UUIDMixin, TenantMixin
from app.utils.money import MoneyColumn

class Payslip(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "payslips"
    
    period_month = Column(Integer, nullable=False)
    period_year = Column(Integer, nullable=False)
    gross_salary = Column(MoneyColumn(), nullable=False)
    net_salary = Column(MoneyColumn(), nullable=False)
    pay_date = Column(Date, nullable=False)
    is_final = Column(String(50), default="false") # Matching frontend choice or Boolean
    pdf_url = Column(String(500))
    
    employee_id = Column(GUID(), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    
    # Relationships
    employee = relationship("Employee", back_populates="payslips")
