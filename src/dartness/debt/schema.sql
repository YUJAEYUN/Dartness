CREATE TABLE IF NOT EXISTS debt_filing (
    receipt TEXT PRIMARY KEY CHECK(length(receipt) = 14 AND receipt NOT GLOB '*[^0-9]*'),
    filer_code TEXT NOT NULL CHECK(length(filer_code) = 8 AND filer_code NOT GLOB '*[^0-9]*'),
    filed_on TEXT NOT NULL CHECK(date(filed_on, '+0 days') IS filed_on),
    title TEXT NOT NULL CHECK(trim(title) <> ''),
    xml_sha256 TEXT NOT NULL CHECK(length(xml_sha256) = 64 AND xml_sha256 NOT GLOB '*[^a-f0-9]*'),
    UNIQUE(receipt, filer_code)
) STRICT;

CREATE TABLE IF NOT EXISTS debt_issue (
    issue_id TEXT PRIMARY KEY CHECK(trim(issue_id) <> ''),
    issuer_code TEXT NOT NULL CHECK(length(issuer_code) = 8 AND issuer_code NOT GLOB '*[^0-9]*'),
    kind TEXT NOT NULL CHECK(trim(kind) <> ''),
    offering TEXT NOT NULL CHECK(trim(offering) <> ''),
    issued_on TEXT NOT NULL CHECK(date(issued_on, '+0 days') IS issued_on),
    maturity_on TEXT NOT NULL CHECK(date(maturity_on, '+0 days') IS maturity_on),
    amount_krw INTEGER NOT NULL CHECK(amount_krw > 0),
    rate_text TEXT NOT NULL,
    CHECK(maturity_on > issued_on),
    UNIQUE(issue_id, issuer_code)
) STRICT;

CREATE TABLE IF NOT EXISTS debt_manager (
    issue_id TEXT NOT NULL REFERENCES debt_issue(issue_id),
    manager TEXT NOT NULL CHECK(trim(manager) <> ''),
    PRIMARY KEY(issue_id, manager)
) STRICT;

-- Composite keys enforce that the filer and issuer are the same legal entity.
CREATE TABLE IF NOT EXISTS debt_evidence (
    receipt TEXT NOT NULL,
    line INTEGER NOT NULL CHECK(line > 0),
    issue_id TEXT NOT NULL,
    issuer_code TEXT NOT NULL,
    issuer_name TEXT NOT NULL CHECK(trim(issuer_name) <> ''),
    section TEXT NOT NULL CHECK(trim(section) <> ''),
    url TEXT NOT NULL CHECK(url LIKE 'https://dart.fss.or.kr/report/viewer.do?%#:~:text=_%'),
    unit TEXT NOT NULL CHECK(unit IN ('원','천원','백만원','억원')),
    cells_json TEXT NOT NULL CHECK(json_array_length(cells_json) IS 10),
    as_of TEXT CHECK(date(as_of, '+0 days') IS as_of),
    PRIMARY KEY(receipt, line),
    FOREIGN KEY(receipt, issuer_code) REFERENCES debt_filing(receipt, filer_code),
    FOREIGN KEY(issue_id, issuer_code) REFERENCES debt_issue(issue_id, issuer_code)
) STRICT;

CREATE INDEX IF NOT EXISTS debt_evidence_issue ON debt_evidence(issue_id);
CREATE INDEX IF NOT EXISTS debt_manager_name ON debt_manager(manager, issue_id);
