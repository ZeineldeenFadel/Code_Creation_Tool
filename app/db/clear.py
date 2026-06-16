from sqlalchemy import text
from app.db.database import SessionLocal, engine

def clear_db():
    db = SessionLocal()
    try:
        print("Clearing all tables in the database...")
        is_postgres = "postgresql" in str(engine.url)
        
        tables = [
            "procedure_indications",
            "procedure_risks",
            "procedures",
            "indications",
            "risks",
            "synonyms",
            "departments",
            "import_jobs",
            "audit_log",
            "icd_mapping"
        ]
        
        if is_postgres:
            # PostgreSQL: Truncate all tables together to handle foreign key dependencies in one transaction
            table_list = ", ".join(tables)
            db.execute(text(f"TRUNCATE TABLE {table_list} RESTART IDENTITY CASCADE;"))
            db.commit()
            print("Truncate committed successfully.")
            
            # Reset sequences in separate transactions to avoid poisoning the main transaction
            for seq in ["indication_code_seq", "risk_code_seq"]:
                try:
                    db.execute(text(f"ALTER SEQUENCE {seq} RESTART WITH 1;"))
                    db.commit()
                    print(f"Sequence {seq} reset successfully.")
                except Exception as seq_err:
                    db.rollback()
                    print(f"Warning: could not reset sequence {seq}: {seq_err}")
        else:
            for table in tables:
                db.execute(text(f"DELETE FROM {table};"))
            try:
                db.execute(text("DELETE FROM sqlite_sequence;"))
            except Exception:
                pass
            db.commit()
            print("SQLite tables cleared successfully.")
            
        print("Database cleared successfully!")
    except Exception as e:
        db.rollback()
        print(f"Error clearing database: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    clear_db()
