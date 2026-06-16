from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from decimal import Decimal

# Department
class DepartmentBase(BaseModel):
    department_name: str
    prefix: Optional[str] = None

class DepartmentCreate(DepartmentBase):
    pass

class DepartmentOut(DepartmentBase):
    department_id: Any
    created_at: datetime
    class Config:
        from_attributes = True

# Indication
class IndicationBase(BaseModel):
    indication_name: str
    confidence_score: Optional[Decimal] = None
    review_status: Optional[str] = None

class IndicationCreate(IndicationBase):
    pass

class IndicationUpdate(BaseModel):
    indication_name: Optional[str] = None
    confidence_score: Optional[Decimal] = None
    review_status: Optional[str] = None

class IndicationOut(IndicationBase):
    indication_id: Any
    indication_code: str
    created_at: datetime
    class Config:
        from_attributes = True

# Risk
class RiskBase(BaseModel):
    risk_name: str
    incidence_rate: Optional[str] = None
    severity: Optional[str] = None
    confidence_score: Optional[Decimal] = None
    review_status: Optional[str] = None

class RiskCreate(RiskBase):
    pass

class RiskUpdate(BaseModel):
    risk_name: Optional[str] = None
    incidence_rate: Optional[str] = None
    severity: Optional[str] = None
    confidence_score: Optional[Decimal] = None
    review_status: Optional[str] = None

class RiskOut(RiskBase):
    risk_id: Any
    risk_code: str
    created_at: datetime
    class Config:
        from_attributes = True

# Procedure
class ProcedureBase(BaseModel):
    procedure_name: str
    procedure_code: Optional[str] = None

class ProcedureCreate(ProcedureBase):
    department_id: Any

class ProcedureUpdate(BaseModel):
    procedure_name: Optional[str] = None

class ProcedureOut(ProcedureBase):
    procedure_id: Any
    procedure_code: str
    department_id: Any
    department_name: Optional[str] = None
    created_at: datetime
    class Config:
        from_attributes = True

# Synonym
class SynonymCreate(BaseModel):
    synonym_name: str
    canonical_code: str
    canonical_type: str  # 'indication' or 'risk'

class SynonymOut(BaseModel):
    synonym_id: Any
    synonym_name: str
    canonical_name: str
    canonical_code: str
    canonical_type: str
    created_at: datetime
    class Config:
        from_attributes = True

# ICD Mapping
class IcdMappingBase(BaseModel):
    icd10pcs_code: Optional[str] = None
    cpt_code: Optional[str] = None
    snomed_code: Optional[str] = None

class IcdMappingCreate(IcdMappingBase):
    procedure_id: Any

class IcdMappingOut(IcdMappingBase):
    mapping_id: Any
    procedure_id: Any
    created_at: datetime
    class Config:
        from_attributes = True

# Import Job
class ImportJobOut(BaseModel):
    job_id: Any
    filename: str
    department_name: str
    status: str
    progress: float
    total_procedures: int
    processed_procedures: int
    error_message: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    class Config:
        from_attributes = True

# Audit Log
class AuditLogOut(BaseModel):
    audit_id: Any
    event_time: datetime
    action_type: str
    entity_type: str
    entity_code: Optional[str] = None
    entity_name: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    class Config:
        from_attributes = True

# Stats
class DashboardStats(BaseModel):
    total_departments: int
    total_procedures: int
    total_indications: int
    total_risks: int
    total_synonyms: int
    total_relationships: int
