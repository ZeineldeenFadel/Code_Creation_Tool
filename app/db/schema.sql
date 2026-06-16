-- Enable citext extension for case-insensitive columns
CREATE EXTENSION IF NOT EXISTS "citext";

-- Sequences for generating indication and risk codes
CREATE SEQUENCE IF NOT EXISTS indication_code_seq START WITH 1;
CREATE SEQUENCE IF NOT EXISTS risk_code_seq START WITH 1;

-- Departments Table
CREATE TABLE IF NOT EXISTS departments (
    department_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    department_name CITEXT NOT NULL UNIQUE,
    prefix VARCHAR(3) NOT NULL UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Procedures Table
CREATE TABLE IF NOT EXISTS procedures (
    procedure_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    procedure_code VARCHAR(50) NOT NULL UNIQUE,
    procedure_name VARCHAR(255) NOT NULL,
    department_id UUID NOT NULL REFERENCES departments(department_id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indications Table
CREATE TABLE IF NOT EXISTS indications (
    indication_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    indication_code VARCHAR(50) NOT NULL UNIQUE,
    indication_name CITEXT NOT NULL UNIQUE,
    confidence_score NUMERIC(5,4),
    review_status VARCHAR(50) DEFAULT 'AI Generated',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Risks Table
CREATE TABLE IF NOT EXISTS risks (
    risk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    risk_code VARCHAR(50) NOT NULL UNIQUE,
    risk_name CITEXT NOT NULL UNIQUE,
    incidence_rate VARCHAR(100),
    severity VARCHAR(50),
    confidence_score NUMERIC(5,4),
    review_status VARCHAR(50) DEFAULT 'AI Generated',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Procedure Indications Mapping
CREATE TABLE IF NOT EXISTS procedure_indications (
    procedure_id UUID REFERENCES procedures(procedure_id) ON DELETE CASCADE,
    indication_id UUID REFERENCES indications(indication_id) ON DELETE CASCADE,
    PRIMARY KEY (procedure_id, indication_id)
);

-- Procedure Risks Mapping
CREATE TABLE IF NOT EXISTS procedure_risks (
    procedure_id UUID REFERENCES procedures(procedure_id) ON DELETE CASCADE,
    risk_id UUID REFERENCES risks(risk_id) ON DELETE CASCADE,
    PRIMARY KEY (procedure_id, risk_id)
);

-- Synonyms Table
CREATE TABLE IF NOT EXISTS synonyms (
    synonym_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    synonym_name CITEXT NOT NULL UNIQUE,
    canonical_name VARCHAR(255) NOT NULL,
    canonical_code VARCHAR(50) NOT NULL,
    canonical_type VARCHAR(20) NOT NULL CHECK (canonical_type IN ('indication', 'risk')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- ICD Mapping Table
CREATE TABLE IF NOT EXISTS icd_mapping (
    mapping_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    procedure_id UUID NOT NULL REFERENCES procedures(procedure_id) ON DELETE CASCADE,
    icd10pcs_code VARCHAR(50),
    cpt_code VARCHAR(50),
    snomed_code VARCHAR(50),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Audit Log Table
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_time TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    action_type VARCHAR(50) NOT NULL,
    entity_type VARCHAR(50) NOT NULL,
    entity_code VARCHAR(50),
    entity_name VARCHAR(255),
    details JSONB
);

-- Indexes for performance scale
CREATE INDEX IF NOT EXISTS idx_procedures_department ON procedures(department_id);
CREATE INDEX IF NOT EXISTS idx_procedure_indications_proc ON procedure_indications(procedure_id);
CREATE INDEX IF NOT EXISTS idx_procedure_indications_ind ON procedure_indications(indication_id);
CREATE INDEX IF NOT EXISTS idx_procedure_risks_proc ON procedure_risks(procedure_id);
CREATE INDEX IF NOT EXISTS idx_procedure_risks_risk ON procedure_risks(risk_id);
CREATE INDEX IF NOT EXISTS idx_icd_mapping_proc ON icd_mapping(procedure_id);
CREATE INDEX IF NOT EXISTS idx_synonyms_name ON synonyms(synonym_name);

-- Import Jobs Table for Async Progress Tracking
CREATE TABLE IF NOT EXISTS import_jobs (
    job_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    filename VARCHAR(255) NOT NULL,
    department_name VARCHAR(255) NOT NULL,
    status VARCHAR(50) DEFAULT 'Pending',
    progress NUMERIC(5,2) DEFAULT 0.0,
    total_procedures NUMERIC DEFAULT 0,
    processed_procedures NUMERIC DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
);

