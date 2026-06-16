import io
import json
import logging
import pandas as pd
from typing import Dict, Any, List
from sqlalchemy.orm import Session
from app.models.models import (
    Department,
    Procedure,
    Indication,
    Risk,
    Synonym,
    IcdMapping,
    AuditLog,
    procedure_indications,
    procedure_risks
)

logger = logging.getLogger(__name__)

def generate_department_excel(db: Session, dept_id: str) -> io.BytesIO:
    """
    Generates a department workbook containing exactly 3 sheets:
    Procedures, Indications, Risks
    """
    dept = db.query(Department).filter(Department.department_id == dept_id).first()
    if not dept:
        raise ValueError("Department not found")
        
    procedures = db.query(Procedure).filter(Procedure.department_id == dept_id).all()
    
    # 1. Procedures
    proc_data = [{
        "Procedure Code": p.procedure_code,
        "Procedure Name": p.procedure_name
    } for p in procedures]
    df_procedures = pd.DataFrame(proc_data)
    
    # 2. Indications
    proc_ind_data = []
    for p in procedures:
        for ind in p.indications:
            proc_ind_data.append({
                "Procedure Code": p.procedure_code,
                "Procedure Name": p.procedure_name,
                "Indication Code": ind.indication_code,
                "Indication Name": ind.indication_name
            })
    df_indications = pd.DataFrame(proc_ind_data)
    
    # 3. Risks
    proc_risk_data = []
    for p in procedures:
        for r in p.risks:
            proc_risk_data.append({
                "Procedure Code": p.procedure_code,
                "Procedure Name": p.procedure_name,
                "Risk Code": r.risk_code,
                "Risk Name": r.risk_name,
                "Incidence Rate": r.incidence_rate or ""
            })
    df_risks = pd.DataFrame(proc_risk_data)
    
    # Write to Excel in memory
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_procedures.to_excel(writer, sheet_name="Procedures", index=False)
        df_indications.to_excel(writer, sheet_name="Indications", index=False)
        df_risks.to_excel(writer, sheet_name="Risks", index=False)
        
    output.seek(0)
    return output

def generate_master_excel(db: Session) -> io.BytesIO:
    """
    Generates the master workbook containing exactly 3 sheets:
    Procedures, Indications, Risks
    """
    procs = db.query(Procedure).all()
    inds = db.query(Indication).order_by(Indication.indication_code).all()
    risks = db.query(Risk).order_by(Risk.risk_code).all()
    
    # 1. Procedures
    proc_data = [{
        "Procedure Code": p.procedure_code,
        "Procedure Name": p.procedure_name,
        "Department Name": p.department.department_name if p.department else ""
    } for p in procs]
    df_procedures = pd.DataFrame(proc_data)
    
    # 2. Indications
    ind_data = [{
        "Indication Code": ind.indication_code,
        "Indication Name": ind.indication_name
    } for ind in inds]
    df_indications = pd.DataFrame(ind_data)
    
    # 3. Risks
    risk_data = [{
        "Risk Code": r.risk_code,
        "Risk Name": r.risk_name
    } for r in risks]
    df_risks = pd.DataFrame(risk_data)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_procedures.to_excel(writer, sheet_name="Procedures", index=False)
        df_indications.to_excel(writer, sheet_name="Indications", index=False)
        df_risks.to_excel(writer, sheet_name="Risks", index=False)
        
    output.seek(0)
    return output

def export_to_google_sheet(service_account_info_json: str, workbook_type: str, db: Session, department_id: str = None) -> Dict[str, Any]:
    """
    Exports sheets to Google Sheets using Google Sheets API.
    """
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    
    if not service_account_info_json:
        raise ValueError("Google Service Account credentials JSON not provided")
        
    try:
        creds_info = json.loads(service_account_info_json)
        credentials = service_account.Credentials.from_service_account_info(
            creds_info,
            scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
        )
        service = build("sheets", "v4", credentials=credentials)
    except Exception as e:
        logger.error(f"Failed to authenticate with Google: {e}")
        raise ValueError(f"Authentication with Google API failed: {e}")
        
    # Get sheets in memory
    excel_file = None
    title = ""
    if workbook_type == "department" and department_id:
        excel_file = generate_department_excel(db, department_id)
        dept = db.query(Department).filter(Department.department_id == department_id).first()
        title = f"{dept.department_name}_Database" if dept else "Department_Database"
    else:
        excel_file = generate_master_excel(db)
        title = "Master_Clinical_Database"
        
    # Read Excel worksheets
    xls = pd.ExcelFile(excel_file)
    sheet_names = xls.sheet_names
    
    # 1. Create a new Google Sheet
    spreadsheet_body = {
        'properties': {
            'title': title
        }
    }
    
    try:
        spreadsheet = service.spreadsheets().create(body=spreadsheet_body, fields='spreadsheetId').execute()
        spreadsheet_id = spreadsheet.get('spreadsheetId')
        
        # Populate each sheet
        for sheet_name in sheet_names:
            df = pd.read_excel(xls, sheet_name=sheet_name)
            # Replace NaN with empty string
            df = df.fillna("")
            
            # Format sheet content
            headers = df.columns.tolist()
            rows = df.values.tolist()
            values = [headers] + rows
            
            # 2. Add sheet tab if not default Sheet1
            if sheet_name != sheet_names[0] or sheet_name != "Sheet1":
                body = {
                    'requests': [
                        {
                            'addSheet': {
                                'properties': {
                                    'title': sheet_name
                                }
                            }
                        }
                    ]
                }
                service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body=body).execute()
                
            # 3. Write data
            range_name = f"'{sheet_name}'!A1"
            value_input_option = "USER_ENTERED"
            write_body = {
                'values': values
            }
            service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=range_name,
                valueInputOption=value_input_option,
                body=write_body
            ).execute()
            
        # Clean up default Sheet1 if it exists and was not renamed
        # (This is standard cleanup if needed, but not strictly necessary)
        
        return {
            "success": True,
            "spreadsheet_id": spreadsheet_id,
            "spreadsheet_url": f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"
        }
    except Exception as e:
        logger.error(f"Google Sheets operation failed: {e}", exc_info=True)
        raise ValueError(f"Failed to write to Google Sheet: {e}")

def export_to_webapp_url(webapp_url: str, workbook_type: str, db: Session, department_id: str = None) -> Dict[str, Any]:
    """
    Sends the database data as JSON to a Google Sheets Web App script URL.
    """
    import httpx
    
    # 1. Fetch data
    procs = db.query(Procedure)
    if workbook_type == "department" and department_id:
        procs = procs.filter(Procedure.department_id == department_id)
        dept = db.query(Department).filter(Department.department_id == department_id).first()
        title = f"{dept.department_name}_Database" if dept else "Department_Database"
    else:
        title = "Master_Clinical_Database"
        
    procs = procs.all()
    
    # Procedures sheet data
    proc_data = []
    for p in procs:
        proc_data.append({
            "Procedure Code": p.procedure_code,
            "Procedure Name": p.procedure_name,
            "Department Name": p.department.department_name if p.department else ""
        })
        
    # Indications sheet data (in legend format for master, or mapped format for department)
    ind_data = []
    if workbook_type == "department" and department_id:
        for p in procs:
            for ind in p.indications:
                ind_data.append({
                    "Procedure Code": p.procedure_code,
                    "Procedure Name": p.procedure_name,
                    "Indication Code": ind.indication_code,
                    "Indication Name": ind.indication_name
                })
    else:
        inds = db.query(Indication).order_by(Indication.indication_code).all()
        for ind in inds:
            ind_data.append({
                "Indication Code": ind.indication_code,
                "Indication Name": ind.indication_name
            })
            
    # Risks sheet data (in legend format for master, or mapped format for department)
    risk_data = []
    if workbook_type == "department" and department_id:
        for p in procs:
            for r in p.risks:
                risk_data.append({
                    "Procedure Code": p.procedure_code,
                    "Procedure Name": p.procedure_name,
                    "Risk Code": r.risk_code,
                    "Risk Name": r.risk_name,
                    "Incidence Rate": r.incidence_rate or ""
                })
    else:
        risks = db.query(Risk).order_by(Risk.risk_code).all()
        for r in risks:
            risk_data.append({
                "Risk Code": r.risk_code,
                "Risk Name": r.risk_name
            })
            
    payload = {
        "workbook_type": workbook_type,
        "title": title,
        "data": {
            "Procedures": proc_data,
            "Indications": ind_data,
            "Risks": risk_data
        }
    }
    
    # 2. POST to webapp_url
    try:
        response = httpx.post(webapp_url, json=payload, follow_redirects=True, timeout=30.0)
        response.raise_for_status()
        
        try:
            res_json = response.json()
        except Exception:
            res_json = {}
            
        return {
            "success": True,
            "spreadsheet_url": res_json.get("spreadsheet_url") or res_json.get("url") or webapp_url,
            "message": res_json.get("message") or "Data pushed successfully to Google Sheets Web App"
        }
    except Exception as e:
        logger.error(f"Failed to post to Google Sheet Web App: {e}", exc_info=True)
        raise ValueError(f"HTTP Post to Google Sheet Web App URL failed: {str(e)}")
