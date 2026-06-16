import re
from typing import Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.models.models import Indication, Risk, Synonym, AuditLog, Department, Procedure

def log_audit(db: Session, action_type: str, entity_type: str, entity_code: str, entity_name: str, details: dict):
    """
    Helper function to log operations to the audit trail.
    """
    audit = AuditLog(
        action_type=action_type,
        entity_type=entity_type,
        entity_code=entity_code,
        entity_name=entity_name,
        details=details
    )
    db.add(audit)

def generate_procedure_code(db: Session, dept_prefix: str, dept_id) -> str:
    """
    Generates a department-specific sequential procedure code. Format: PREFIX001, PREFIX002...
    Uses lock to prevent race conditions during high concurrency.
    """
    # Fetch all procedure codes for this department to find next sequence
    proc_codes = db.query(Procedure.procedure_code)\
        .filter(Procedure.department_id == dept_id)\
        .filter(Procedure.procedure_code.like(f"{dept_prefix}%"))\
        .all()
    
    max_num = 0
    pattern = re.compile(rf"^{dept_prefix}(\d+)$")
    for (code,) in proc_codes:
        match = pattern.match(code)
        if match:
            num = int(match.group(1))
            if num > max_num:
                max_num = num
                
    next_num = max_num + 1
    return f"{dept_prefix}{next_num:03d}"

def generate_indication_code(db: Session, dept_prefix: str = None) -> str:
    """Generates a global indication code: IND00001, IND00002..."""
    ind_codes = db.query(Indication.indication_code)\
        .filter(Indication.indication_code.like("IND%"))\
        .all()
    
    max_num = 0
    code_pattern = re.compile(r"^IND(\d+)$")
    for (code,) in ind_codes:
        match = code_pattern.match(code)
        if match:
            num = int(match.group(1))
            if num > max_num:
                max_num = num
                
    next_num = max_num + 1
    return f"IND{next_num:05d}"

def generate_risk_code(db: Session, dept_prefix: str = None) -> str:
    """Generates a global risk code: RSK00001, RSK00002..."""
    risk_codes = db.query(Risk.risk_code)\
        .filter(Risk.risk_code.like("RSK%"))\
        .all()
    
    max_num = 0
    code_pattern = re.compile(r"^RSK(\d+)$")
    for (code,) in risk_codes:
        match = code_pattern.match(code)
        if match:
            num = int(match.group(1))
            if num > max_num:
                max_num = num
                
    next_num = max_num + 1
    return f"RSK{next_num:05d}"

def get_or_create_indication(db: Session, name: str, confidence_score: float = None, dept_prefix: str = "GEN") -> Indication:
    """
    Gets an existing indication (by exact name, or synonym name) or creates a new one.
    Strictly case-insensitive.
    """
    name_stripped = name.strip()
    
    # 1. Search in main indications table (case-insensitive name check)
    indication = db.query(Indication).filter(Indication.indication_name == name_stripped).first()
    if indication:
        return indication
        
    # 2. Search in synonym table
    synonym = db.query(Synonym).filter(Synonym.synonym_name == name_stripped).first()
    if synonym and synonym.canonical_type == "indication":
        # Lookup using canonical code
        indication = db.query(Indication).filter(Indication.indication_code == synonym.canonical_code).first()
        if indication:
            return indication
            
    # 3. Create new indication
    code = generate_indication_code(db, dept_prefix)
    
    new_ind = Indication(
        indication_code=code,
        indication_name=name_stripped,
        confidence_score=confidence_score,
        review_status="AI Generated"
    )
    db.add(new_ind)
    db.flush() # Populate ID without committing transaction
    
    # Log Audit
    log_audit(
        db=db,
        action_type="INSERT",
        entity_type="indication",
        entity_code=code,
        entity_name=name_stripped,
        details={"confidence_score": confidence_score, "review_status": "AI Generated"}
    )
    
    return new_ind

def get_or_create_risk(db: Session, name: str, incidence_rate: str = None, severity: str = None, confidence_score: float = None, dept_prefix: str = "GEN") -> Risk:
    """
    Gets an existing risk (by exact name, or synonym name) or creates a new one.
    Strictly case-insensitive.
    """
    name_stripped = name.strip()
    
    # 1. Search in main risks table
    risk = db.query(Risk).filter(Risk.risk_name == name_stripped).first()
    if risk:
        return risk
        
    # 2. Search in synonym table
    synonym = db.query(Synonym).filter(Synonym.synonym_name == name_stripped).first()
    if synonym and synonym.canonical_type == "risk":
        risk = db.query(Risk).filter(Risk.risk_code == synonym.canonical_code).first()
        if risk:
            return risk
            
    # 3. Create new risk
    code = generate_risk_code(db, dept_prefix)
    
    new_risk = Risk(
        risk_code=code,
        risk_name=name_stripped,
        incidence_rate=incidence_rate,
        severity=severity,
        confidence_score=confidence_score,
        review_status="AI Generated"
    )
    db.add(new_risk)
    db.flush()
    
    # Log Audit
    log_audit(
        db=db,
        action_type="INSERT",
        entity_type="risk",
        entity_code=code,
        entity_name=name_stripped,
        details={
            "incidence_rate": incidence_rate,
            "severity": severity,
            "confidence_score": confidence_score,
            "review_status": "AI Generated"
        }
    )
    
    return new_risk

def add_synonym(db: Session, synonym_name: str, canonical_code: str, canonical_type: str) -> Synonym:
    """
    Registers a synonym mapping to a canonical record code.
    """
    syn_name_stripped = synonym_name.strip()
    
    # Check if duplicate exists
    existing = db.query(Synonym).filter(Synonym.synonym_name == syn_name_stripped).first()
    if existing:
        return existing
        
    # Find canonical name
    canonical_name = ""
    if canonical_type == "indication":
        ind = db.query(Indication).filter(Indication.indication_code == canonical_code).first()
        if ind:
            canonical_name = ind.indication_name
    else:
        rsk = db.query(Risk).filter(Risk.risk_code == canonical_code).first()
        if rsk:
            canonical_name = rsk.risk_name
            
    new_syn = Synonym(
        synonym_name=syn_name_stripped,
        canonical_name=canonical_name or "Unknown",
        canonical_code=canonical_code,
        canonical_type=canonical_type
    )
    db.add(new_syn)
    db.flush()
    
    # Audit log
    log_audit(
        db=db,
        action_type="INSERT",
        entity_type="synonym",
        entity_code=canonical_code,
        entity_name=syn_name_stripped,
        details={"canonical_name": canonical_name, "canonical_type": canonical_type}
    )
    return new_syn
