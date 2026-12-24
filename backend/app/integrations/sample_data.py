"""Realistic sample business data used by mock integration providers and demo seeding."""
from __future__ import annotations

import io
from datetime import datetime, timedelta

SAMPLE_EMAILS: list[dict[str, str]] = [
    {
        "sender_name": "Mark Lee", "sender_email": "mark.lee@brightretail.com",
        "subject": "URGENT: Payment gateway outage affecting checkout",
        "body": "Hi team,\n\nOur payment gateway integration has been failing since 8am and customers cannot complete "
                "checkout. This is urgent and is costing us sales every hour.\n\nPlease investigate the outage "
                "immediately and restore service by end of day.\nCould you also send us a status update by tomorrow "
                "morning?\n\nThanks,\nMark Lee\nHead of E-commerce, Bright Retail",
    },
    {
        "sender_name": "Acme Billing", "sender_email": "billing@acmesupplies.com",
        "subject": "Invoice INV-2041 is now overdue",
        "body": "Dear Accounts Team,\n\nInvoice INV-2041 for $12,450.00 dated November 20 is now 15 days overdue. "
                "Kindly process the payment within 3 business days to avoid a late fee of 2%.\n\nA copy of the "
                "invoice is attached for your reference.\n\nRegards,\nAcme Supplies Billing Department",
    },
    {
        "sender_name": "Sarah Kim", "sender_email": "sarah.kim@northwind.io",
        "subject": "Request for proposal - annual support contract",
        "body": "Hello,\n\nWe are evaluating vendors for our annual operations support contract worth roughly "
                "$180,000. Could you prepare a proposal with pricing tiers and SLAs by Friday?\nPlease also "
                "schedule a 30 minute demo for our procurement team next week.\n\nBest regards,\nSarah Kim\n"
                "Procurement Lead, Northwind",
    },
    {
        "sender_name": "James Miller", "sender_email": "james.miller@opspilot.local",
        "subject": "Onboarding for two new hires starting January 5",
        "body": "Hi Ops,\n\nTwo new analysts join the finance team on January 5. Please make sure laptops, system "
                "access and badges are ready before their start date.\n- Order two laptops with the standard image\n"
                "- Create accounts in the ERP and email systems\n- Book the onboarding orientation session\n\n"
                "Thanks,\nJames",
    },
    {
        "sender_name": "Linda Park", "sender_email": "linda.park@globexcorp.com",
        "subject": "Contract renewal and NDA review",
        "body": "Dear Legal Team,\n\nOur master services agreement expires on January 31. Please review the "
                "attached renewal terms and the updated NDA, and send any redlines before January 15 so we can "
                "finalize the agreement.\n\nKind regards,\nLinda Park\nGlobex Corporation",
    },
    {
        "sender_name": "Tom Becker", "sender_email": "tom.becker@clientco.com",
        "subject": "Very disappointed with delayed shipment",
        "body": "Hello,\n\nI am frustrated that our order #48213 is now two weeks late with no update. This delay "
                "is unacceptable and is affecting our own customers.\nPlease provide a firm delivery date today and "
                "explain what went wrong.\n\nTom Becker",
    },
    {
        "sender_name": "IT Alerts", "sender_email": "alerts@monitoring.opspilot.local",
        "subject": "Critical: database server disk usage at 95%",
        "body": "Automated alert: the primary database server disk usage reached 95%. Action required: free up "
                "space or expand the volume immediately to prevent an outage.\nEnsure backups complete before "
                "any maintenance.",
    },
    {
        "sender_name": "Priya Sharma", "sender_email": "manager@opspilot.local",
        "subject": "Q1 planning meeting - availability",
        "body": "Hi all,\n\nI'd like to schedule our Q1 planning meeting for next Tuesday. Please confirm your "
                "availability by Thursday and review the draft agenda before the meeting.\n\nThanks,\nPriya",
    },
    {
        "sender_name": "TechWeekly", "sender_email": "newsletter@techweekly.com",
        "subject": "This week's top 10 productivity tools - 20% off webinar",
        "body": "Discover this week's top productivity tools. Register for our webinar and get a special offer of "
                "20% off. Limited time only! Unsubscribe at any time.",
    },
    {
        "sender_name": "Facilities", "sender_email": "facilities@opspilot.local",
        "subject": "FYI: Office closed on December 31",
        "body": "For your information, the office will be closed on December 31 for the holiday. No action needed. "
                "Remote access will remain available.",
    },
    {
        "sender_name": "Rachel Adams", "sender_email": "rachel.adams@opspilot.local",
        "subject": "Customer escalation: Bright Retail refund request",
        "body": "Team,\n\nBright Retail has escalated their refund request for the November service credits "
                "($3,200). We need to resolve this within 2 days.\nPlease review the account history and prepare a "
                "refund recommendation for approval.\n\nRachel",
    },
    {
        "sender_name": "Kevin Ortiz", "sender_email": "kevin.ortiz@vendorhub.com",
        "subject": "Quarterly vendor performance review",
        "body": "Hello,\n\nAs part of our quarterly review, could you share your delivery performance metrics and "
                "any open issues by December 30? We would also like to arrange a call in early January.\n\n"
                "Best,\nKevin Ortiz\nVendorHub",
    },
    {
        "sender_name": "Security Team", "sender_email": "security@opspilot.local",
        "subject": "Action required: annual security awareness training",
        "body": "All employees must complete the annual security awareness training by January 10. Please log in "
                "to the training portal and complete the module. Managers should ensure their teams comply.",
    },
    {
        "sender_name": "Nina Patel", "sender_email": "nina.patel@greenleaf.co",
        "subject": "Thank you for the excellent support",
        "body": "Hi team,\n\nJust wanted to say thank you for the excellent support during our migration last week. "
                "We really appreciate how quickly the issues were resolved. Great work!\n\nNina",
    },
    {
        "sender_name": "Payroll System", "sender_email": "payroll@opspilot.local",
        "subject": "Payroll approval needed before December 28",
        "body": "The December payroll run is ready for review. Please approve the payroll batch before December 28 "
                "to ensure employees are paid on time. Total payroll amount: $248,900.",
    },
    {
        "sender_name": "Lottery Desk", "sender_email": "winner@prize-claims.biz",
        "subject": "Congratulations! You have won $1,000,000",
        "body": "You are the lucky winner of our lottery! Claim your prize now by sending a wire transfer fee. "
                "Act now, this offer expires soon!",
    },
]


def sample_drive_files(now: datetime) -> list[dict]:
    """Metadata for the mock Google Drive provider."""
    return [
        {"external_id": "mock-drive-001", "name": "Vendor-invoices-Q4.csv", "mime_type": "text/csv",
         "modified_at": now - timedelta(days=1)},
        {"external_id": "mock-drive-002", "name": "Client-onboarding-checklist.txt", "mime_type": "text/plain",
         "modified_at": now - timedelta(days=2)},
        {"external_id": "mock-drive-003", "name": "Security-audit-findings.txt", "mime_type": "text/plain",
         "modified_at": now - timedelta(days=3)},
        {"external_id": "mock-drive-004", "name": "Project-rollout-plan.xlsx",
         "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "modified_at": now - timedelta(days=4)},
        {"external_id": "mock-drive-005", "name": "Service-agreement-draft.docx",
         "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "modified_at": now - timedelta(days=5)},
    ]


def _xlsx_bytes(now: datetime) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None  # a new workbook always has one sheet
    ws.title = "Rollout"
    ws.append(["Task", "Owner", "Due Date", "Priority", "Status"])
    rows = [
        ("Finalize rollout communication plan", "Priya Sharma", now + timedelta(days=3), "High", "Open"),
        ("Configure production monitoring dashboards", "Noah Brown", now + timedelta(days=6), "High", "Open"),
        ("Train support team on new workflow", "Rachel Adams", now + timedelta(days=10), "Medium", "Open"),
        ("Archive legacy process documents", "Emma Wilson", now - timedelta(days=2), "Low", "Done"),
        ("Collect pilot feedback from regional offices", "Ethan Clark", now + timedelta(days=14), "Medium", "Open"),
    ]
    for task, owner, due, priority, status in rows:
        ws.append([task, owner, due.strftime("%Y-%m-%d"), priority, status])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _docx_bytes(now: datetime) -> bytes:
    import docx

    document = docx.Document()
    document.add_heading("Service Agreement - Draft", level=1)
    document.add_paragraph("This Service Agreement is entered into between OpsPilot Services LLC and Northwind "
                           "Logistics Inc. (the parties), effective January 1, 2027.")
    document.add_paragraph("The total contract value is $96,000 payable in quarterly installments. Either party may "
                           "terminate with 60 days written notice. Governing law: State of New York.")
    document.add_heading("Action items", level=2)
    document.add_paragraph(f"Legal to review the liability clause by {(now + timedelta(days=7)):%B %d, %Y}",
                           style="List Bullet")
    document.add_paragraph("Finance to confirm the payment schedule", style="List Bullet")
    document.add_paragraph("Sign the final agreement before the effective date", style="List Bullet")
    document.add_paragraph("Prepared by: Ava Martinez")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def sample_drive_content(external_id: str, now: datetime) -> bytes:
    if external_id == "mock-drive-001":
        lines = ["Invoice,Vendor,Amount,Due Date,Status",
                 f"INV-3301,Acme Supplies,$4,200.00,{(now + timedelta(days=5)):%Y-%m-%d},Open",
                 f"INV-3302,Globex Corporation,$18,750.00,{(now + timedelta(days=12)):%Y-%m-%d},Open",
                 f"INV-3290,Initech LLC,$2,980.00,{(now - timedelta(days=3)):%Y-%m-%d},Overdue",
                 f"INV-3275,VendorHub,$7,400.00,{(now - timedelta(days=20)):%Y-%m-%d},Paid"]
        return "\n".join(lines).encode("utf-8")
    if external_id == "mock-drive-002":
        return (
            "Client Onboarding Checklist - Northwind Logistics\n\n"
            "Action items:\n"
            f"- Send the welcome pack to the client by {(now + timedelta(days=2)):%B %d}\n"
            "- Set up the client workspace and user accounts\n"
            "- Schedule the kickoff meeting with the account team\n"
            f"- Confirm billing details with Finance within 5 days\n\n"
            "Contact: Sarah Kim (sarah.kim@northwind.io)\n"
        ).encode("utf-8")
    if external_id == "mock-drive-003":
        return (
            "Security Audit Findings - December\n\nExecutive summary: the audit identified 3 high-risk findings.\n"
            "Finding 1: Several service accounts use passwords older than 180 days. Rotate all service account "
            f"passwords by {(now + timedelta(days=4)):%B %d}.\n"
            "Finding 2: VPN access logs are not retained. IT must enable log retention for 90 days.\n"
            "Finding 3: Two laptops are missing disk encryption. Ensure encryption is enabled immediately.\n"
            "Compliance deadline for remediation: end of month.\n"
        ).encode("utf-8")
    if external_id == "mock-drive-004":
        return _xlsx_bytes(now)
    if external_id == "mock-drive-005":
        return _docx_bytes(now)
    raise KeyError(external_id)


def sample_calendar_events(now: datetime) -> list[dict]:
    base = now.replace(minute=0, second=0, microsecond=0)
    return [
        {"external_id": "mock-cal-001", "title": "Weekly operations stand-up", "start": base + timedelta(days=1, hours=1),
         "duration": 30, "location": "Conference Room A", "attendees": ["manager@opspilot.local"]},
        {"external_id": "mock-cal-002", "title": "Northwind proposal review", "start": base + timedelta(days=2, hours=3),
         "duration": 60, "location": "Teams", "attendees": ["olivia.davis@opspilot.local"]},
        {"external_id": "mock-cal-003", "title": "Q1 planning workshop", "start": base + timedelta(days=7),
         "duration": 120, "location": "Board Room", "attendees": ["admin@opspilot.local", "manager@opspilot.local"]},
        {"external_id": "mock-cal-004", "title": "Vendor performance call - VendorHub",
         "start": base + timedelta(days=9, hours=2), "duration": 45, "location": "Zoom",
         "attendees": ["kevin.ortiz@vendorhub.com"]},
    ]
