import json
from datetime import datetime
from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, UploadFile, File, Form, status
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from app.config import settings
from app.db.database import get_db, engine, Base
from app.models import models
from app.schemas import schemas
from app.services.import_service import process_import_job_task
from app.services.export_service import (
    generate_department_excel,
    generate_master_excel,
    export_to_google_sheet,
    export_to_webapp_url
)
from app.services.deduplication_engine import (
    get_or_create_indication,
    get_or_create_risk,
    generate_procedure_code,
    log_audit,
    add_synonym
)
from app.services.ai_service import ai_service

# Initialize Database tables
try:
    Base.metadata.create_all(bind=engine)
except Exception as e:
    print(f"Database table initialization warning: {e}")

app = FastAPI(title=settings.PROJECT_NAME)

# CORS configuration
origins = [o.strip() for o in settings.BACKEND_CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Clears the gate for your local frontend browser traffic
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- DEPARTMENTS ---

@app.post("/departments", response_model=schemas.DepartmentOut, status_code=status.HTTP_201_CREATED)
def create_department(dept: schemas.DepartmentCreate, db: Session = Depends(get_db)):
    dept_name = dept.department_name.strip()
    existing = db.query(models.Department).filter(models.Department.department_name == dept_name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Department with this name already exists")
        
    prefix = dept.prefix or dept_name[:3].upper()
    # Check prefix uniqueness
    existing_prefix = db.query(models.Department).filter(models.Department.prefix == prefix).first()
    if existing_prefix:
        raise HTTPException(status_code=400, detail=f"Prefix '{prefix}' is already taken.")
        
    db_dept = models.Department(department_name=dept_name, prefix=prefix)
    db.add(db_dept)
    db.flush()
    
    log_audit(
        db=db,
        action_type="INSERT",
        entity_type="department",
        entity_code=prefix,
        entity_name=dept_name,
        details={"prefix": prefix}
    )
    db.commit()
    return db_dept

@app.get("/departments", response_model=List[schemas.DepartmentOut])
def list_departments(db: Session = Depends(get_db)):
    return db.query(models.Department).order_by(models.Department.department_name).all()


# --- PROCEDURES ---

@app.get("/procedures")
def list_procedures(
    search: Optional[str] = None,
    department_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    query = db.query(models.Procedure)
    if search:
        query = query.filter(models.Procedure.procedure_name.ilike(f"%{search}%") | models.Procedure.procedure_code.ilike(f"%{search}%"))
    if department_id:
        query = query.filter(models.Procedure.department_id == department_id)
        
    total = query.count()
    items = query.order_by(models.Procedure.procedure_code).offset(skip).limit(limit).all()
    
    # Structure return with extra fields
    result = []
    for item in items:
        result.append({
            "procedure_id": str(item.procedure_id),
            "procedure_code": item.procedure_code,
            "procedure_name": item.procedure_name,
            "department_id": str(item.department_id),
            "department_name": item.department.department_name if item.department else "",
            "created_at": item.created_at,
            "indications": [{
                "indication_id": str(i.indication_id),
                "indication_code": i.indication_code,
                "indication_name": i.indication_name,
                "confidence_score": float(i.confidence_score) if i.confidence_score is not None else 1.0,
                "review_status": i.review_status
            } for i in item.indications],
            "risks": [{
                "risk_id": str(r.risk_id),
                "risk_code": r.risk_code,
                "risk_name": r.risk_name,
                "incidence_rate": r.incidence_rate,
                "severity": r.severity,
                "confidence_score": float(r.confidence_score) if r.confidence_score is not None else 1.0,
                "review_status": r.review_status
            } for r in item.risks],
            "icd_mappings": [{
                "mapping_id": str(m.mapping_id),
                "icd10pcs_code": m.icd10pcs_code,
                "cpt_code": m.cpt_code,
                "snomed_code": m.snomed_code
            } for m in item.icd_mappings]
        })
        
    return {"total": total, "items": result}

@app.post("/procedures/process")
def process_single_procedure(
    procedure_name: str = Form(...),
    department_id: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    Directly process a single procedure: create code, invoke AI, and save.
    """
    dept = db.query(models.Department).filter(models.Department.department_id == department_id).first()
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
        
    existing = db.query(models.Procedure).filter(
        models.Procedure.procedure_name == procedure_name.strip(),
        models.Procedure.department_id == department_id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Procedure already exists in this department")
        
    proc_code = generate_procedure_code(db, dept.prefix, dept.department_id)
    
    new_proc = models.Procedure(
        procedure_code=proc_code,
        procedure_name=procedure_name.strip(),
        department_id=dept.department_id
    )
    db.add(new_proc)
    db.flush()
    
    log_audit(
        db=db,
        action_type="INSERT",
        entity_type="procedure",
        entity_code=proc_code,
        entity_name=procedure_name,
        details={"department_id": str(dept.department_id), "department_name": dept.department_name}
    )
    
    # Process AI indications/risks
    try:
        ai_data = ai_service.generate_clinical_data(procedure_name)
        
        # Link indications
        for ind_item in ai_data.get("indications", []):
            ind_name = ind_item.get("name")
            conf = ind_item.get("confidence_score", 1.0)
            if ind_name:
                ind_record = get_or_create_indication(db, ind_name, conf, dept.prefix)
                if ind_record not in new_proc.indications:
                    new_proc.indications.append(ind_record)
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
                risk_record = get_or_create_risk(db, risk_name, incidence, severity, conf, dept.prefix)
                if risk_record not in new_proc.risks:
                    new_proc.risks.append(risk_record)
                    log_audit(
                        db=db,
                        action_type="INSERT",
                        entity_type="relationship",
                        entity_code=f"{proc_code}<->{risk_record.risk_code}",
                        entity_name="procedure_risk",
                        details={"procedure_code": proc_code, "risk_code": risk_record.risk_code}
                    )
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"AI Processing failed: {str(e)}")
        
    db.commit()
    return {"success": True, "procedure_code": proc_code}

@app.post("/procedures/import")
def upload_procedures_file(
    background_tasks: BackgroundTasks,
    department_name: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Endpoint to upload TXT, CSV, or XLSX files of procedures, processing asynchronously.
    """
    filename = file.filename
    file_bytes = file.file.read()
    
    # Store import job entry
    job = models.ImportJob(
        filename=filename,
        department_name=department_name,
        status="Pending",
        progress=0.0
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    
    # Push job execution to background tasks
    background_tasks.add_task(
        process_import_job_task,
        job_id=job.job_id,
        file_bytes=file_bytes,
        filename=filename,
        department_name=department_name
    )
    
    return {"job_id": str(job.job_id), "status": "Pending"}

@app.get("/import/status/{job_id}", response_model=schemas.ImportJobOut)
def get_import_job_status(job_id: str, db: Session = Depends(get_db)):
    job = db.query(models.ImportJob).filter(models.ImportJob.job_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found")
    return job

@app.get("/import/jobs", response_model=List[schemas.ImportJobOut])
def list_import_jobs(db: Session = Depends(get_db)):
    return db.query(models.ImportJob).order_by(models.ImportJob.created_at.desc()).limit(20).all()


# --- INDICATIONS ---

@app.get("/indications")
def list_indications(
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    query = db.query(models.Indication)
    if search:
        query = query.filter(models.Indication.indication_name.ilike(f"%{search}%") | models.Indication.indication_code.ilike(f"%{search}%"))
    if status_filter:
        query = query.filter(models.Indication.review_status == status_filter)
        
    total = query.count()
    items = query.order_by(models.Indication.indication_code).offset(skip).limit(limit).all()
    
    return {"total": total, "items": items}

@app.put("/indications/{indication_id}", response_model=schemas.IndicationOut)
def update_indication(
    indication_id: str,
    update_data: schemas.IndicationUpdate,
    db: Session = Depends(get_db)
):
    ind = db.query(models.Indication).filter(models.Indication.indication_id == indication_id).first()
    if not ind:
        raise HTTPException(status_code=404, detail="Indication not found")
        
    details = {}
    if update_data.indication_name is not None:
        old_name = ind.indication_name
        ind.indication_name = update_data.indication_name
        details["name_change"] = {"from": old_name, "to": update_data.indication_name}
    if update_data.confidence_score is not None:
        old_conf = float(ind.confidence_score) if ind.confidence_score else None
        ind.confidence_score = update_data.confidence_score
        details["confidence_change"] = {"from": old_conf, "to": float(update_data.confidence_score)}
    if update_data.review_status is not None:
        old_status = ind.review_status
        ind.review_status = update_data.review_status
        details["status_change"] = {"from": old_status, "to": update_data.review_status}
        
    log_audit(
        db=db,
        action_type="UPDATE",
        entity_type="indication",
        entity_code=ind.indication_code,
        entity_name=ind.indication_name,
        details=details
    )
    db.commit()
    db.refresh(ind)
    return ind


# --- RISKS ---

@app.get("/risks")
def list_risks(
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    query = db.query(models.Risk)
    if search:
        query = query.filter(models.Risk.risk_name.ilike(f"%{search}%") | models.Risk.risk_code.ilike(f"%{search}%"))
    if status_filter:
        query = query.filter(models.Risk.review_status == status_filter)
        
    total = query.count()
    items = query.order_by(models.Risk.risk_code).offset(skip).limit(limit).all()
    
    return {"total": total, "items": items}

@app.put("/risks/{risk_id}", response_model=schemas.RiskOut)
def update_risk(
    risk_id: str,
    update_data: schemas.RiskUpdate,
    db: Session = Depends(get_db)
):
    risk = db.query(models.Risk).filter(models.Risk.risk_id == risk_id).first()
    if not risk:
        raise HTTPException(status_code=404, detail="Risk not found")
        
    details = {}
    if update_data.risk_name is not None:
        old_name = risk.risk_name
        risk.risk_name = update_data.risk_name
        details["name_change"] = {"from": old_name, "to": update_data.risk_name}
    if update_data.incidence_rate is not None:
        old_rate = risk.incidence_rate
        risk.incidence_rate = update_data.incidence_rate
        details["incidence_change"] = {"from": old_rate, "to": update_data.incidence_rate}
    if update_data.severity is not None:
        old_sev = risk.severity
        risk.severity = update_data.severity
        details["severity_change"] = {"from": old_sev, "to": update_data.severity}
    if update_data.confidence_score is not None:
        old_conf = float(risk.confidence_score) if risk.confidence_score else None
        risk.confidence_score = update_data.confidence_score
        details["confidence_change"] = {"from": old_conf, "to": float(update_data.confidence_score)}
    if update_data.review_status is not None:
        old_status = risk.review_status
        risk.review_status = update_data.review_status
        details["status_change"] = {"from": old_status, "to": update_data.review_status}
        
    log_audit(
        db=db,
        action_type="UPDATE",
        entity_type="risk",
        entity_code=risk.risk_code,
        entity_name=risk.risk_name,
        details=details
    )
    db.commit()
    db.refresh(risk)
    return risk


# --- SYNONYMS & MERGING ---

@app.get("/synonyms", response_model=List[schemas.SynonymOut])
def list_synonyms(db: Session = Depends(get_db)):
    return db.query(models.Synonym).order_by(models.Synonym.synonym_name).all()

@app.post("/synonyms", response_model=schemas.SynonymOut)
def create_synonym(synonym: schemas.SynonymCreate, db: Session = Depends(get_db)):
    syn = add_synonym(
        db=db,
        synonym_name=synonym.synonym_name,
        canonical_code=synonym.canonical_code,
        canonical_type=synonym.canonical_type
    )
    db.commit()
    return syn

@app.post("/synonyms/merge")
def merge_synonym(
    source_name: str = Form(...),
    target_code: str = Form(...),
    target_type: str = Form(...), # 'indication' or 'risk'
    db: Session = Depends(get_db)
):
    """
    Merges/maps a duplicate/alternative name to a canonical item.
    Updates relationships and creates synonym mapping.
    """
    target_code = target_code.strip()
    source_name = source_name.strip()
    
    # Add synonym mapping
    syn = add_synonym(db, source_name, target_code, target_type)
    
    # Migrate relationships
    if target_type == "indication":
        canonical = db.query(models.Indication).filter(models.Indication.indication_code == target_code).first()
        duplicate = db.query(models.Indication).filter(models.Indication.indication_name == source_name).first()
        if duplicate and canonical:
            # Re-link procedures that pointed to the duplicate indication
            procedures_to_relink = db.query(models.Procedure).filter(models.Procedure.indications.contains(duplicate)).all()
            for proc in procedures_to_relink:
                if duplicate in proc.indications:
                    proc.indications.remove(duplicate)
                if canonical not in proc.indications:
                    proc.indications.append(canonical)
            # Remove duplicate indication
            db.delete(duplicate)
            log_audit(db, "DELETE", "indication", duplicate.indication_code, duplicate.indication_name, {"merged_into": target_code})
            
    elif target_type == "risk":
        canonical = db.query(models.Risk).filter(models.Risk.risk_code == target_code).first()
        duplicate = db.query(models.Risk).filter(models.Risk.risk_name == source_name).first()
        if duplicate and canonical:
            procedures_to_relink = db.query(models.Procedure).filter(models.Procedure.risks.contains(duplicate)).all()
            for proc in procedures_to_relink:
                if duplicate in proc.risks:
                    proc.risks.remove(duplicate)
                if canonical not in proc.risks:
                    proc.risks.append(canonical)
            db.delete(duplicate)
            log_audit(db, "DELETE", "risk", duplicate.risk_code, duplicate.risk_name, {"merged_into": target_code})
            
    db.commit()
    return {"success": True, "message": f"Successfully mapped '{source_name}' to code '{target_code}'."}


# --- RELATIONSHIPS ---

@app.get("/relationships")
def get_relationships(type: str = "indications", db: Session = Depends(get_db)):
    """
    View global relationships mapping: Procedure <-> Indication or Procedure <-> Risk.
    """
    if type == "indications":
        results = db.execute(
            models.procedure_indications.select()
        ).all()
        return [{"procedure_id": str(r[0]), "indication_id": str(r[1])} for r in results]
    else:
        results = db.execute(
            models.procedure_risks.select()
        ).all()
        return [{"procedure_id": str(r[0]), "risk_id": str(r[1])} for r in results]


# --- AUDIT LOGS ---

@app.get("/audit", response_model=List[schemas.AuditLogOut])
def get_audit_logs(limit: int = 100, db: Session = Depends(get_db)):
    return db.query(models.AuditLog).order_by(models.AuditLog.event_time.desc()).limit(limit).all()


# --- DASHBOARD STATS ---

@app.get("/dashboard/stats", response_model=schemas.DashboardStats)
def get_dashboard_stats(db: Session = Depends(get_db)):
    total_depts = db.query(models.Department).count()
    total_procs = db.query(models.Procedure).count()
    total_inds = db.query(models.Indication).count()
    total_risks = db.query(models.Risk).count()
    total_syns = db.query(models.Synonym).count()
    
    # Count mappings
    ind_rels = db.execute(func.count(models.procedure_indications.c.procedure_id)).scalar() or 0
    risk_rels = db.execute(func.count(models.procedure_risks.c.procedure_id)).scalar() or 0
    total_rels = ind_rels + risk_rels
    
    return {
        "total_departments": total_depts,
        "total_procedures": total_procs,
        "total_indications": total_inds,
        "total_risks": total_risks,
        "total_synonyms": total_syns,
        "total_relationships": total_rels
    }


# --- EXPORTS ---

@app.get("/exports/excel")
def export_excel(
    workbook_type: str = "master", # 'master' or 'department'
    department_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    Stream generated Excel spreadsheet for download.
    """
    if workbook_type == "department":
        if not department_id:
            raise HTTPException(status_code=400, detail="department_id is required for department workbook type")
        file_stream = generate_department_excel(db, department_id)
        dept = db.query(models.Department).filter(models.Department.department_id == department_id).first()
        filename = f"{dept.prefix}_Database.xlsx" if dept else "Department_Database.xlsx"
    else:
        file_stream = generate_master_excel(db)
        filename = "Master_Clinical_Database.xlsx"
        
    return StreamingResponse(
        file_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@app.post("/exports/google-sheet")
def export_google_sheet(
    workbook_type: str = Form("master"),
    department_id: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    """
    Export database workbook directly to a new Google Sheet.
    """
    if settings.GOOGLE_SHEET_WEBAPP_URL:
        try:
            res = export_to_webapp_url(
                webapp_url=settings.GOOGLE_SHEET_WEBAPP_URL,
                workbook_type=workbook_type,
                db=db,
                department_id=department_id
            )
            return res
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    creds = settings.GOOGLE_SERVICE_ACCOUNT_JSON
    is_valid_json = False
    if creds:
        try:
            json.loads(creds)
            if "..." not in creds:
                is_valid_json = True
        except Exception:
            pass

    if not is_valid_json:
        # Check if environment variable points to a file path containing JSON
        path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON_PATH")
        if path and os.path.exists(path):
            try:
                with open(path, "r") as f:
                    file_creds = f.read()
                    json.loads(file_creds)
                    creds = file_creds
                    is_valid_json = True
            except Exception:
                pass
                
    if not is_valid_json:
        raise HTTPException(
            status_code=400,
            detail="Google Sheets API credentials (GOOGLE_SERVICE_ACCOUNT_JSON) not configured or invalid on backend."
        )
        
    try:
        res = export_to_google_sheet(
            service_account_info_json=creds,
            workbook_type=workbook_type,
            db=db,
            department_id=department_id
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- DELETE ENDPOINTS ---

@app.delete("/departments/{department_id}")
def delete_department(department_id: str, db: Session = Depends(get_db)):
    dept = db.query(models.Department).filter(models.Department.department_id == department_id).first()
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
    
    log_audit(db, "DELETE", "department", dept.prefix, dept.department_name, {"prefix": dept.prefix})
    db.delete(dept)
    db.commit()
    return {"success": True}

@app.delete("/procedures/{procedure_id}")
def delete_procedure(procedure_id: str, db: Session = Depends(get_db)):
    proc = db.query(models.Procedure).filter(models.Procedure.procedure_id == procedure_id).first()
    if not proc:
        raise HTTPException(status_code=404, detail="Procedure not found")
    
    log_audit(db, "DELETE", "procedure", proc.procedure_code, proc.procedure_name, {"department_id": str(proc.department_id)})
    db.delete(proc)
    db.commit()
    return {"success": True}

@app.delete("/indications/{indication_id}")
def delete_indication(indication_id: str, db: Session = Depends(get_db)):
    ind = db.query(models.Indication).filter(models.Indication.indication_id == indication_id).first()
    if not ind:
        raise HTTPException(status_code=404, detail="Indication not found")
    
    log_audit(db, "DELETE", "indication", ind.indication_code, ind.indication_name, {})
    db.query(models.Synonym).filter(models.Synonym.canonical_code == ind.indication_code).delete(synchronize_session=False)
    db.delete(ind)
    db.commit()
    return {"success": True}

@app.delete("/risks/{risk_id}")
def delete_risk(risk_id: str, db: Session = Depends(get_db)):
    risk = db.query(models.Risk).filter(models.Risk.risk_id == risk_id).first()
    if not risk:
        raise HTTPException(status_code=404, detail="Risk not found")
    
    log_audit(db, "DELETE", "risk", risk.risk_code, risk.risk_name, {})
    db.query(models.Synonym).filter(models.Synonym.canonical_code == risk.risk_code).delete(synchronize_session=False)
    db.delete(risk)
    db.commit()
    return {"success": True}

@app.delete("/synonyms/{synonym_id}")
def delete_synonym(synonym_id: str, db: Session = Depends(get_db)):
    syn = db.query(models.Synonym).filter(models.Synonym.synonym_id == synonym_id).first()
    if not syn:
        raise HTTPException(status_code=404, detail="Synonym not found")
    
    log_audit(db, "DELETE", "synonym", syn.canonical_code, syn.synonym_name, {"canonical_name": syn.canonical_name, "canonical_type": syn.canonical_type})
    db.delete(syn)
    db.commit()
    return {"success": True}

