import os
import io
import time
import logging
from datetime import datetime
from typing import List
import pandas as pd
from sqlalchemy.orm import Session
from app.db.database import SessionLocal
from app.models.models import ImportJob, Department, Procedure
from app.services.ai_service import ai_service
from app.services.deduplication_engine import (
    get_or_create_indication,
    get_or_create_risk,
    generate_procedure_code,
    log_audit
)

logger = logging.getLogger(__name__)

def parse_file_content(file_bytes: bytes, filename: str) -> List[str]:
    """
    Parses procedures from file bytes depending on file type.
    """
    ext = os.path.splitext(filename.lower())[1]
    procedures = []
    
    if ext == ".txt":
        content = file_bytes.decode("utf-8", errors="ignore")
        # Line-by-line reading
        for line in content.splitlines():
            line_str = line.strip()
            if line_str and not line_str.startswith("#"):
                procedures.append(line_str)
                
    elif ext == ".csv":
        df = pd.read_csv(io.BytesIO(file_bytes))
        # Look for procedure_name, name, or just first column
        col_name = None
        for col in df.columns:
            if "procedure" in col.lower() or "name" in col.lower():
                col_name = col
                break
        if not col_name and len(df.columns) > 0:
            col_name = df.columns[0]
            
        if col_name:
            procedures = df[col_name].dropna().map(str).map(str.strip).tolist()
            
    elif ext in [".xlsx", ".xls"]:
        df = pd.read_excel(io.BytesIO(file_bytes))
        col_name = None
        for col in df.columns:
            if "procedure" in col.lower() or "name" in col.lower():
                col_name = col
                break
        if not col_name and len(df.columns) > 0:
            col_name = df.columns[0]
            
        if col_name:
            procedures = df[col_name].dropna().map(str).map(str.strip).tolist()
            
    else:
        raise ValueError(f"Unsupported file format: {ext}")
        
    return [p for p in procedures if p]

def process_import_job_task(job_id: str, file_bytes: bytes, filename: str, department_name: str):
    """
    Background worker task to process a bulk import.
    """
    db: Session = SessionLocal()
    try:
        # Update status to Processing
        job = db.query(ImportJob).filter(ImportJob.job_id == job_id).first()
        if not job:
            return
        job.status = "Processing"
        job.progress = 0.0
        db.commit()
        
        # 1. Parse procedures
        procedures_list = parse_file_content(file_bytes, filename)
        if not procedures_list:
            job.status = "Failed"
            job.error_message = "No procedures found in the file."
            job.completed_at = datetime.utcnow()
            db.commit()
            return
            
        job.total_procedures = len(procedures_list)
        db.commit()
        
        # 2. Get or create Department and calculate Prefix
        dept_name_stripped = department_name.strip()
        dept = db.query(Department).filter(Department.department_name == dept_name_stripped).first()
        if not dept:
            # Generate department prefix
            prefix = dept_name_stripped[:3].upper()
            # Ensure unique prefix
            existing_prefix = db.query(Department).filter(Department.prefix == prefix).first()
            counter = 1
            original_prefix = prefix
            while existing_prefix:
                prefix = f"{original_prefix[:2]}{counter}"
                existing_prefix = db.query(Department).filter(Department.prefix == prefix).first()
                counter += 1
                
            dept = Department(department_name=dept_name_stripped, prefix=prefix)
            db.add(dept)
            db.flush()
            
            # Log audit
            log_audit(
                db=db,
                action_type="INSERT",
                entity_type="department",
                entity_code=prefix,
                entity_name=dept_name_stripped,
                details={"prefix": prefix}
            )
            db.commit()
            
        dept_prefix = dept.prefix
        dept_id = dept.department_id
        
        processed_count = 0
        
        for proc_name in procedures_list:
            # Check if procedure already exists in department
            existing_proc = db.query(Procedure).filter(
                Procedure.procedure_name == proc_name,
                Procedure.department_id == dept_id
            ).first()
            
            if existing_proc:
                processed_count += 1
                job.processed_procedures = processed_count
                job.progress = round((processed_count / len(procedures_list)) * 100, 2)
                db.commit()
                continue
                
            # Create code
            proc_code = generate_procedure_code(db, dept_prefix, dept_id)
            
            new_proc = Procedure(
                procedure_code=proc_code,
                procedure_name=proc_name,
                department_id=dept_id
            )
            db.add(new_proc)
            db.flush()
            
            # Audit log procedure
            log_audit(
                db=db,
                action_type="INSERT",
                entity_type="procedure",
                entity_code=proc_code,
                entity_name=proc_name,
                details={"department_id": str(dept_id), "department_name": dept_name_stripped}
            )
            
            # 3. Call Groq AI service for this procedure
            try:
                ai_data = ai_service.generate_clinical_data(proc_name)
                
                # Link indications
                for ind_item in ai_data.get("indications", []):
                    ind_name = ind_item.get("name")
                    conf = ind_item.get("confidence_score", 1.0)
                    if ind_name:
                        ind_record = get_or_create_indication(db, ind_name, conf, dept_prefix)
                        if ind_record not in new_proc.indications:
                            new_proc.indications.append(ind_record)
                            # Audit log relationship
                            log_audit(
                                db=db,
                                action_type="INSERT",
                                entity_type="relationship",
                                entity_code=f"{proc_code}<->{ind_record.indication_code}",
                                entity_name="procedure_indication",
                                details={"procedure_code": proc_code, "indication_code": ind_record.indication_code}
                            )
                            
                # Link risks
                for risk_item in ai_data.get("risks", []):
                    risk_name = risk_item.get("name")
                    incidence = risk_item.get("incidence_rate")
                    severity = risk_item.get("severity")
                    conf = risk_item.get("confidence_score", 1.0)
                    if risk_name:
                        risk_record = get_or_create_risk(db, risk_name, incidence, severity, conf, dept_prefix)
                        if risk_record not in new_proc.risks:
                            new_proc.risks.append(risk_record)
                            # Audit log relationship
                            log_audit(
                                db=db,
                                action_type="INSERT",
                                entity_type="relationship",
                                entity_code=f"{proc_code}<->{risk_record.risk_code}",
                                entity_name="procedure_risk",
                                details={"procedure_code": proc_code, "risk_code": risk_record.risk_code}
                            )
            except Exception as ai_err:
                logger.error(f"Error generating clinical data for {proc_name}: {ai_err}")
                # We continue imports even if one procedure fails AI mapping
                
            processed_count += 1
            job.processed_procedures = processed_count
            job.progress = round((processed_count / len(procedures_list)) * 100, 2)
            db.commit()
            
            # Throttling delay to prevent hitting API rate limits (30 RPM) during bulk imports
            if len(procedures_list) > 1:
                time.sleep(2.2)  # Sleep 2.2s to guarantee < 30 RPM
            else:
                time.sleep(1.0)
            
        # Finish job
        job.status = "Completed"
        job.completed_at = datetime.utcnow()
        db.commit()
        
    except Exception as e:
        logger.error(f"Failed to process import job {job_id}: {e}", exc_info=True)
        try:
            job = db.query(ImportJob).filter(ImportJob.job_id == job_id).first()
            if job:
                job.status = "Failed"
                job.error_message = str(e)
                job.completed_at = datetime.utcnow()
                db.commit()
        except Exception as db_err:
            logger.error(f"Database error writing job status: {db_err}")
    finally:
        db.close()
