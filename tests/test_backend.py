import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Set environment variables for testing before imports
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SUPABASE_URL"] = "https://mock.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "mock"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "mock"
os.environ["GROQ_API_KEY"] = "mock"

from app.db.database import Base, get_db
from app.main import app
from app.models import models
from app.services.deduplication_engine import (
    get_or_create_indication,
    get_or_create_risk,
    generate_procedure_code,
    add_synonym
)

from sqlalchemy.pool import StaticPool

# Setup testing in-memory SQLite engine with StaticPool to share connection
engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# Override get_db dependency in FastAPI app
def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture(autouse=True)
def run_around_tests():
    # Setup: Create tables
    Base.metadata.create_all(bind=engine)
    yield
    # Teardown: Drop tables
    Base.metadata.drop_all(bind=engine)

client = TestClient(app)

def test_create_department():
    response = client.post("/departments", json={"department_name": "Dermatology", "prefix": "DER"})
    assert response.status_code == 201
    data = response.json()
    assert data["department_name"] == "Dermatology"
    assert data["prefix"] == "DER"

def test_deduplication_indication():
    db = TestingSessionLocal()
    
    # Create initial indication
    ind1 = get_or_create_indication(db, "Pain", 0.95, "DER")
    db.commit()
    assert ind1.indication_code == "IND00001"
    
    # Try fetching the same, check deduplication (should reuse existing record)
    ind2 = get_or_create_indication(db, "pain", 0.90, "DER") # Case-insensitive check
    db.commit()
    assert ind1.indication_id == ind2.indication_id
    assert ind2.indication_code == "IND00001"
    
    # Map a synonym
    add_synonym(db, "Localized Pain", "IND00001", "indication")
    db.commit()
    
    # Retrieve using synonym name
    ind3 = get_or_create_indication(db, "Localized Pain", None, "DER")
    db.commit()
    assert ind3.indication_id == ind1.indication_id
    db.close()

def test_deduplication_risk():
    db = TestingSessionLocal()
    
    rsk1 = get_or_create_risk(db, "Infection", "1 in 100", "Moderate", 0.88, "DER")
    db.commit()
    assert rsk1.risk_code == "RSK00001"
    
    rsk2 = get_or_create_risk(db, "infection", "1 in 50", "Severe", 0.92, "DER")
    db.commit()
    assert rsk1.risk_id == rsk2.risk_id
    db.close()

def test_generate_procedure_code():
    db = TestingSessionLocal()
    dept = models.Department(department_name="Neurology", prefix="NEU")
    db.add(dept)
    db.commit()
    
    code1 = generate_procedure_code(db, "NEU", dept.department_id)
    assert code1 == "NEU001"
    
    # Save a procedure with that code
    proc1 = models.Procedure(procedure_code=code1, procedure_name="EEG", department_id=dept.department_id)
    db.add(proc1)
    db.commit()
    
    code2 = generate_procedure_code(db, "NEU", dept.department_id)
    assert code2 == "NEU002"
    db.close()

def test_dashboard_stats():
    # Insert mock data to verify stats
    db = TestingSessionLocal()
    dept = models.Department(department_name="Cardiology", prefix="CAR")
    db.add(dept)
    db.commit()
    db.close()
    
    response = client.get("/dashboard/stats")
    assert response.status_code == 200
    data = response.json()
    assert data["total_departments"] == 1
    assert data["total_procedures"] == 0
