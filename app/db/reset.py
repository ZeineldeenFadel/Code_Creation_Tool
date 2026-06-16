from app.db.database import engine, Base
from app.models import models
from app.db.seed import seed_db
from sqlalchemy import text

def reset_db():
    print("Dropping all existing tables...")
    # Drop all tables using SQLAlchemy metadata
    Base.metadata.drop_all(bind=engine)
    
    # We also drop the CITEXT extension or database tables completely if needed,
    # but dropping all tables is enough and avoids permissions issues.
    # Just in case, let's execute standard drops for any leftover sequences if SQL schema is used.
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("DROP SEQUENCE IF EXISTS indication_code_seq CASCADE;"))
            connection.execute(text("DROP SEQUENCE IF EXISTS risk_code_seq CASCADE;"))
            transaction.commit()
        except Exception as e:
            transaction.rollback()
            print(f"Non-critical warning dropping sequences: {e}")
            
    print("Re-creating all database tables...")
    Base.metadata.create_all(bind=engine)
    
    print("Seeding initial data...")
    seed_db()
    print("Database has been reset and seeded successfully.")

if __name__ == "__main__":
    reset_db()
