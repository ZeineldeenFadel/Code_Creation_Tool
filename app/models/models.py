import uuid
from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKey,
    Numeric,
    Table,
    Text,
    JSON,
    UUID as GenericUUID,
)
from sqlalchemy.types import TypeDecorator
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, CITEXT as PG_CITEXT, JSONB as PG_JSONB
from sqlalchemy.orm import relationship
from app.db.database import Base

# Custom TypeDecorators to automatically select SQLite types during tests
class UUID(TypeDecorator):
    impl = PG_UUID
    cache_ok = True
    def __init__(self, as_uuid=True, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.as_uuid = as_uuid
        
    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(GenericUUID(as_uuid=self.as_uuid))
        else:
            return dialect.type_descriptor(PG_UUID(as_uuid=self.as_uuid))

class CITEXT(TypeDecorator):
    impl = PG_CITEXT
    cache_ok = True
    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(collation="NOCASE"))
        else:
            return dialect.type_descriptor(PG_CITEXT())


class JSONB(TypeDecorator):
    impl = PG_JSONB
    cache_ok = True
    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(JSON())
        else:
            return dialect.type_descriptor(PG_JSONB())




# Association table for many-to-many relationship: Procedure <-> Indication
procedure_indications = Table(
    "procedure_indications",
    Base.metadata,
    Column("procedure_id", UUID(as_uuid=True), ForeignKey("procedures.procedure_id", ondelete="CASCADE"), primary_key=True),
    Column("indication_id", UUID(as_uuid=True), ForeignKey("indications.indication_id", ondelete="CASCADE"), primary_key=True),
)

# Association table for many-to-many relationship: Procedure <-> Risk
procedure_risks = Table(
    "procedure_risks",
    Base.metadata,
    Column("procedure_id", UUID(as_uuid=True), ForeignKey("procedures.procedure_id", ondelete="CASCADE"), primary_key=True),
    Column("risk_id", UUID(as_uuid=True), ForeignKey("risks.risk_id", ondelete="CASCADE"), primary_key=True),
)

class Department(Base):
    __tablename__ = "departments"
    
    department_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    department_name = Column(CITEXT, nullable=False, unique=True)
    prefix = Column(String(3), nullable=False, unique=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    
    procedures = relationship("Procedure", back_populates="department", cascade="all, delete-orphan")

class Procedure(Base):
    __tablename__ = "procedures"
    
    procedure_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    procedure_code = Column(String(50), nullable=False, unique=True)
    procedure_name = Column(String(255), nullable=False)
    department_id = Column(UUID(as_uuid=True), ForeignKey("departments.department_id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    
    department = relationship("Department", back_populates="procedures")
    indications = relationship("Indication", secondary=procedure_indications, back_populates="procedures")
    risks = relationship("Risk", secondary=procedure_risks, back_populates="procedures")
    icd_mappings = relationship("IcdMapping", back_populates="procedure", cascade="all, delete-orphan")

class Indication(Base):
    __tablename__ = "indications"
    
    indication_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    indication_code = Column(String(50), nullable=False, unique=True)
    indication_name = Column(CITEXT, nullable=False, unique=True)
    confidence_score = Column(Numeric(5, 4), nullable=True)
    review_status = Column(String(50), default="AI Generated")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    
    procedures = relationship("Procedure", secondary=procedure_indications, back_populates="indications")

class Risk(Base):
    __tablename__ = "risks"
    
    risk_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    risk_code = Column(String(50), nullable=False, unique=True)
    risk_name = Column(CITEXT, nullable=False, unique=True)
    incidence_rate = Column(String(100), nullable=True)
    severity = Column(String(50), nullable=True)
    confidence_score = Column(Numeric(5, 4), nullable=True)
    review_status = Column(String(50), default="AI Generated")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    
    procedures = relationship("Procedure", secondary=procedure_risks, back_populates="risks")

class Synonym(Base):
    __tablename__ = "synonyms"
    
    synonym_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    synonym_name = Column(CITEXT, nullable=False, unique=True)
    canonical_name = Column(String(255), nullable=False)
    canonical_code = Column(String(50), nullable=False)
    canonical_type = Column(String(20), nullable=False) # 'indication' or 'risk'
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

class IcdMapping(Base):
    __tablename__ = "icd_mapping"
    
    mapping_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    procedure_id = Column(UUID(as_uuid=True), ForeignKey("procedures.procedure_id", ondelete="CASCADE"), nullable=False)
    icd10pcs_code = Column(String(50), nullable=True)
    cpt_code = Column(String(50), nullable=True)
    snomed_code = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    
    procedure = relationship("Procedure", back_populates="icd_mappings")

class AuditLog(Base):
    __tablename__ = "audit_log"
    
    audit_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_time = Column(DateTime(timezone=True), default=datetime.utcnow)
    action_type = Column(String(50), nullable=False) # INSERT, UPDATE, DELETE
    entity_type = Column(String(50), nullable=False) # department, procedure, indication, risk, synonym, icd_mapping, relationship
    entity_code = Column(String(50), nullable=True)
    entity_name = Column(String(255), nullable=True)
    details = Column(JSONB, nullable=True)

class ImportJob(Base):
    __tablename__ = "import_jobs"
    
    job_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    filename = Column(String(255), nullable=False)
    department_name = Column(String(255), nullable=False)
    status = Column(String(50), default="Pending") # Pending, Processing, Completed, Failed
    progress = Column(Numeric(5, 2), default=0.0)
    total_procedures = Column(Numeric, default=0)
    processed_procedures = Column(Numeric, default=0)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)

