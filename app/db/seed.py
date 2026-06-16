from sqlalchemy.orm import Session
from app.db.database import SessionLocal, engine, Base
from app.models import models
from app.services.deduplication_engine import (
    get_or_create_indication,
    get_or_create_risk,
    generate_procedure_code,
    log_audit,
    add_synonym
)

def seed_db():
    db: Session = SessionLocal()
    try:
        # Create tables
        Base.metadata.create_all(bind=engine)
        
        # Check if already seeded
        if db.query(models.Department).first():
            print("Database already has data. Skipping seed.")
            return
            
        print("Seeding initial data...")
        
        # 1. Departments
        depts_data = [
            ("Dermatology", "DER"),
            ("Cardiology", "CAR"),
            ("Neurology", "NEU"),
            ("Orthopedics", "ORT")
        ]
        
        depts = {}
        for name, prefix in depts_data:
            dept = models.Department(department_name=name, prefix=prefix)
            db.add(dept)
            db.flush()
            depts[name] = dept
            log_audit(db, "INSERT", "department", prefix, name, {"prefix": prefix, "is_seed": True})
            
        # 2. Add some standard indications and risks
        pain = get_or_create_indication(db, "Pain", 1.0, "DER")
        burn_injury = get_or_create_indication(db, "Burn Injury", 1.0, "DER")
        wound_care = get_or_create_indication(db, "Wound Care", 1.0, "DER")
        skin_abscess = get_or_create_indication(db, "Skin Abscess", 1.0, "DER")
        ecg_ind = get_or_create_indication(db, "Arrhythmia", 0.95, "CAR")
        
        infection = get_or_create_risk(db, "Infection", "1 in 100", "Moderate", 0.95, "DER")
        bleeding = get_or_create_risk(db, "Bleeding", "1 in 50", "Mild", 0.90, "DER")
        scarring = get_or_create_risk(db, "Scarring", "1 in 10", "Mild", 0.85, "DER")
        allergic_rx = get_or_create_risk(db, "Allergic Reaction", "1 in 1000", "Moderate", 0.90, "CAR")
        
        # 3. Add Synonyms
        add_synonym(db, "Surgical Site Infection", infection.risk_code, "risk")
        add_synonym(db, "SSI", infection.risk_code, "risk")
        add_synonym(db, "Wound Infection", infection.risk_code, "risk")
        add_synonym(db, "Localized Pain", pain.indication_code, "indication")
        add_synonym(db, "Procedure Site Pain", pain.indication_code, "indication")
        
        # 4. Add Procedures
        # DER001: Dressing of burn
        p1_code = generate_procedure_code(db, "DER", depts["Dermatology"].department_id)
        p1 = models.Procedure(
            procedure_code=p1_code,
            procedure_name="Dressing of burn",
            department_id=depts["Dermatology"].department_id
        )
        p1.indications.extend([burn_injury, pain])
        p1.risks.extend([infection, scarring])
        db.add(p1)
        db.flush()
        log_audit(db, "INSERT", "procedure", p1_code, "Dressing of burn", {"is_seed": True})
        
        # DER002: Dressing of wound
        p2_code = generate_procedure_code(db, "DER", depts["Dermatology"].department_id)
        p2 = models.Procedure(
            procedure_code=p2_code,
            procedure_name="Dressing of wound",
            department_id=depts["Dermatology"].department_id
        )
        p2.indications.extend([wound_care, pain])
        p2.risks.extend([infection])
        db.add(p2)
        db.flush()
        log_audit(db, "INSERT", "procedure", p2_code, "Dressing of wound", {"is_seed": True})
        
        # DER003: Incision and drainage of skin abscess
        p3_code = generate_procedure_code(db, "DER", depts["Dermatology"].department_id)
        p3 = models.Procedure(
            procedure_code=p3_code,
            procedure_name="Incision and drainage of skin abscess",
            department_id=depts["Dermatology"].department_id
        )
        p3.indications.extend([skin_abscess, pain])
        p3.risks.extend([infection, bleeding, scarring])
        db.add(p3)
        db.flush()
        log_audit(db, "INSERT", "procedure", p3_code, "Incision and drainage of skin abscess", {"is_seed": True})
        
        # CAR001: Electrocardiogram (ECG)
        p4_code = generate_procedure_code(db, "CAR", depts["Cardiology"].department_id)
        p4 = models.Procedure(
            procedure_code=p4_code,
            procedure_name="Electrocardiogram (ECG)",
            department_id=depts["Cardiology"].department_id
        )
        p4.indications.extend([ecg_ind])
        p4.risks.extend([allergic_rx])
        db.add(p4)
        db.flush()
        log_audit(db, "INSERT", "procedure", p4_code, "Electrocardiogram (ECG)", {"is_seed": True})

        
        db.commit()
        print("Database seeding completed successfully.")
        
    except Exception as e:
        db.rollback()
        print(f"Error seeding database: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    seed_db()
