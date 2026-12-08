"""Generate the deterministic fictional policy handbook.

The document is synthetic.  Company names, systems, people, limits and
procedures are invented for this experiment and do not describe any real
organisation.  A fixed seed and fixed insertion order make the output
byte-for-byte reproducible.
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from tokenization import TokenCounter, sha256_text, write_json

SEED = 20261207
COMPANY = "Larkspur Systems"
VERSION = "7.4"
EFFECTIVE = "1 January 2026"


@dataclass
class Section:
    title: str
    paragraphs: list[str]
    filler_topic: str
    filler_count: int
    filler: list[str] = field(default_factory=list)


SECTIONS: list[Section] = [
    Section(
        title="1. Purpose, Scope and How to Use This Handbook",
        filler_topic="policy scope and interpretation",
        filler_count=7,
        paragraphs=[
            f"This handbook sets out the internal policies of {COMPANY}, a fictional company used only for a "
            "research experiment about prompt caching. It applies to every employee, fixed-term contractor, "
            "intern and approved agency worker who receives a company account. The handbook is written for a "
            "company of roughly 1,400 people with offices in three countries and a fully distributed engineering "
            "group.",
            f"Policy version {VERSION} takes effect on {EFFECTIVE}. It replaces version 7.3 and every earlier "
            "version. The People Operations team owns the handbook, but individual sections are maintained by "
            "the team named at the end of the section. Where a local law, works council agreement or registered "
            "employment contract gives an employee a stronger right, that stronger right applies. Nothing in this "
            "handbook removes a statutory entitlement.",
            "The handbook uses four terms throughout. A business day is Monday to Friday, excluding public "
            "holidays at the employee's registered work location. Core hours are the period when colleagues "
            "should be reachable for live collaboration. A manager is the person recorded as the employee's "
            "direct line manager in the people system. A written approval is a decision recorded in the named "
            "system, not an informal chat message.",
            "Employees should read the sections that apply to their role and return the acknowledgement form "
            "within ten business days of joining. Returning the form confirms that the employee has read the "
            "handbook; it does not transfer responsibility for following it. Managers are expected to discuss "
            "the sections on working hours, leave, expenses, security and travel during the first month.",
            "If a situation is not covered, employees should ask People Operations before acting. People "
            "Operations aims to answer a policy question within two business days. If the question needs a "
            "decision from another team, People Operations will name the owner and the expected response date. "
            "Employees should not treat silence as approval.",
            "The handbook is reviewed every twelve months. Changes that affect pay, leave or working time are "
            "communicated at least thirty days before they take effect unless a law requires a shorter period. "
            "Minor corrections, link changes and clarifications can be published immediately. The version "
            "history at the end of the handbook records every change.",
        ],
    ),
    Section(
        title="2. Working Hours, Core Collaboration and Overtime",
        filler_topic="working time and scheduling",
        filler_count=8,
        paragraphs=[
            f"The standard workweek at {COMPANY} is 37.5 hours. Full-time employees normally work seven and a "
            "half hours on each of five days, including a thirty-minute unpaid break. Part-time schedules are "
            "set out in the employment contract and should not be changed without a written variation approved "
            "by the department lead and People Operations.",
            "Core collaboration hours are 10:00 to 15:00 in the employee's local time, Monday to Thursday. "
            "Meetings that need more than three participants should be scheduled inside those hours whenever "
            "possible. Friday is a focus day: recurring internal meetings should not start before 11:00, and "
            "teams are encouraged to use written updates instead of standing calls.",
            "Employees record their working time in the Tempo system. The record is used for capacity planning, "
            "client billing where relevant, and legal rest-period checks. It is not used for continuous "
            "performance monitoring. Managers review time records weekly and raise missing entries with the "
            "employee before the end of the following week.",
            "Approved overtime is paid at the employee's normal rate or taken as time off in lieu at 1.5 times "
            "the extra hours. Overtime must be approved in advance by the manager, except in an emergency where "
            "approval can be recorded within one business day. Weekend work that lasts more than four hours "
            "requires a written rest plan before the next Monday.",
            "Employees should have at least eleven consecutive hours of rest between the end of one working day "
            "and the start of the next. If a production incident or client emergency makes that impossible, the "
            "manager must record the exception and offer a late start or a shorter day within the same week.",
            "The on-call rotation lasts seven days and is published four weeks in advance. On-call engineers "
            "receive a stipend of 250 USD for each completed rotation, plus time off in lieu for call-outs that "
            "exceed three hours in total. Handover notes are due by 10:00 on the first business day after the "
            "rotation ends.",
            "A manager may approve a temporary change to an employee's schedule for up to eight weeks. Changes "
            "longer than eight weeks require a contract variation. Employees who need a permanent change for "
            "health, caring or accessibility reasons should contact People Operations; the request is handled "
            "under the flexible-work process and does not require the employee to disclose a diagnosis.",
        ],
    ),
    Section(
        title="3. Remote Work, Hybrid Arrangements and Home Office Support",
        filler_topic="remote and hybrid work",
        filler_count=8,
        paragraphs=[
            "Employees may work remotely for up to two days per week. The arrangement is available to everyone "
            "whose role does not require a physical presence, and it does not need a formal contract change. "
            "Employees should agree the pattern with their manager and record it in the Atlas people system so "
            "that colleagues can see when the person is usually on site.",
            "A fully remote arrangement is available by exception. The request must explain the business case, "
            "the expected collaboration pattern and the employee's registered work location. The department lead "
            "and People Operations must approve it in writing. A fully remote agreement is reviewed after six "
            "months and then annually.",
            "The company provides a home office stipend of 750 USD every three years. The stipend can be used for "
            "a desk, an ergonomic chair, lighting, a monitor arm or other furniture that makes the home workspace "
            "safe. It is separate from the annual equipment reimbursement limit described in Section 5. Receipts "
            "are required, and the purchase must be made through ExpenseDesk.",
            "Employees who work remotely at least eight days per month may claim a monthly internet allowance of "
            "50 USD. The allowance is paid through payroll and is not a reimbursement of a specific bill. A "
            "coworking membership can be approved up to 200 USD per month when the employee's home environment "
            "is unsuitable for confidential work and a company office is not within reasonable travelling "
            "distance.",
            "Work from another country is allowed for up to twenty business days per calendar year, subject to "
            "tax and immigration review. The employee must submit the request at least fifteen business days "
            "before travel. People Operations will confirm whether the destination creates a payroll, permanent "
            "establishment or data-transfer issue. Working from a country under sanctions or export controls is "
            "not permitted.",
            "Remote employees must use the company VPN on managed devices whenever they access internal systems. "
            "Confidential conversations should take place in a private room or with a headset that reduces the "
            "chance of being overheard. Public cafés, airport lounges and shared trains are not appropriate for "
            "restricted data, even with a privacy screen.",
            "Managers should judge remote work by outcomes, not by the number of hours a status indicator is "
            "green. Teams are encouraged to publish their collaboration pattern, keep meeting notes in the team "
            "space, and avoid scheduling important decisions in channels that exclude remote colleagues. A "
            "hybrid meeting should have a named facilitator and a shared document open to everyone.",
        ],
    ),
    Section(
        title="4. Leave, Time Off and Family Support",
        filler_topic="leave planning and coverage",
        filler_count=9,
        paragraphs=[
            "Employees receive 24 days of annual leave per calendar year, accruing at two days per completed "
            "month. Annual leave can be taken in half-day units. Employees may carry over a maximum of five "
            "unused days into the next year; carried-over days must be used by 31 March. Leave that is not used "
            "by that date is forfeited unless local law says otherwise.",
            "Planned leave should be requested at least 14 days in advance through the Atlas people system. "
            "Managers should respond within three business days. A request is not approved until the manager "
            "records the decision and the team's coverage plan is visible. Emergency leave can be requested on "
            "the day and recorded retrospectively.",
            "Employees receive 10 days of paid sick leave per year. A doctor's note is required after three "
            "consecutive days of absence. Managers should not ask for medical details beyond the information "
            "needed to arrange cover and any workplace adjustment. Sick leave is not counted against annual "
            "leave and does not need to be made up.",
            "The primary caregiver is entitled to 18 weeks of paid parental leave. The secondary caregiver is "
            "entitled to 8 weeks of paid parental leave. Leave can start up to four weeks before the expected "
            "birth or placement and must be taken within twelve months. Employees should notify People "
            "Operations at least eight weeks before the intended start date where practical.",
            "Employees receive 5 days of paid bereavement leave for the death of an immediate family member. "
            "Immediate family includes a spouse or partner, child, parent, sibling, grandparent and "
            "grandchild. Two days of paid bereavement leave are available for an extended family member or a "
            "close friend. Additional unpaid leave can be requested from the manager.",
            "Jury duty is paid for up to 10 days. Employees should send the summons to People Operations as soon "
            "as it arrives. The company will not require the employee to use annual leave for jury duty. If the "
            "service lasts longer than ten days, People Operations will discuss the remaining period with the "
            "employee.",
            "After five years of continuous service, employees may take a four-week paid sabbatical once every "
            "five years. The sabbatical must be approved at least three months in advance and should not overlap "
            "with a critical delivery period. The employee's role is held during the sabbatical, but internal "
            "projects may be reassigned.",
            "Every employee receives one paid volunteer day per year. The day can be used for a registered "
            "charity, a community organisation or a school activity. Employees should record the organisation "
            "and the date in Atlas. The company does not require a minimum donation or fundraising target.",
            "Unused annual leave is paid out only where local law requires it. Employees who leave the company "
            "should confirm their final leave balance with People Operations before their last working day. "
            "Overpayment of leave or salary is recovered through the normal payroll process, with a written "
            "explanation and a reasonable repayment period.",
        ],
    ),
    Section(
        title="5. Equipment, Home Office Furniture and Reimbursement",
        filler_topic="equipment claims and asset records",
        filler_count=8,
        paragraphs=[
            "The annual equipment reimbursement limit is 500 USD per employee. The limit covers keyboards, "
            "mice, headsets, monitors, monitor arms, cables, desk lamps, webcams and other small items that are "
            "used for work. The limit resets on 1 January and cannot be carried into the next year. Unused "
            "amount does not become a cash payment.",
            "Furniture, phones, tablets, gaming devices, subscriptions and items that are primarily for personal "
            "use are not eligible under the equipment limit. A desk or chair should be claimed under the home "
            "office stipend in Section 3. A phone needed for work is supplied by IT and remains company "
            "property.",
            "Receipts are required for every equipment claim above 25 USD. The receipt must show the vendor, "
            "date, item description and amount. Claims are submitted through ExpenseDesk within 30 days of the "
            "purchase. A manager approves the claim, and Finance performs a quarterly audit of a sample of "
            "claims.",
            "Company-owned equipment is recorded in the Atlas asset register. Employees must report lost or "
            "stolen equipment within 24 hours so that IT can disable accounts and start the insurance process. "
            "Deliberate damage or repeated loss may be investigated under the disciplinary procedure, but an "
            "ordinary accident is not treated as misconduct.",
            "Equipment is depreciated over three years for accounting purposes. Employees do not need to return "
            "small accessories such as a keyboard or headset when they leave, unless the item was supplied as "
            "part of a specialised role. Laptops, monitors above 300 USD and security keys must be returned by "
            "the last working day.",
            "A replacement can be claimed before the end of the three-year cycle when the item is broken and "
            "repair is not economic. The employee should attach the IT assessment to the ExpenseDesk claim. If "
            "the replacement takes the employee above the annual limit, the manager can ask IT to supply the "
            "item from central stock instead.",
            "Employees should not buy equipment from a vendor that cannot provide a receipt or that requires "
            "payment through a personal account with no invoice. IT can advise on approved vendors. Purchases "
            "above 500 USD, even when the annual limit would allow them, require an IT purchase order and a "
            "security review before the order is placed.",
        ],
    ),
    Section(
        title="6. Travel, Accommodation and Meals",
        filler_topic="travel booking and trip approval",
        filler_count=9,
        paragraphs=[
            "Business travel must be pre-approved at least 14 days before departure. The approval is recorded in "
            "Compass and names the purpose, destination, dates and estimated cost. Travel booked less than "
            "fourteen days before departure needs a written exception from the department lead. Urgent travel "
            "for a client or incident should be approved before the booking is made whenever possible.",
            "Flights under six hours are booked in economy class. Flights of six hours or more may be booked in "
            "premium economy. Business class requires approval from a vice president and is normally limited to "
            "flights longer than nine hours or to travel that requires the employee to work on arrival. Rail "
            "travel should be used instead of a flight when the journey takes less than four hours door to door.",
            "Hotel limits are 220 USD per night in Tier 1 cities, 160 USD per night in Tier 2 cities and 120 USD "
            "per night elsewhere. The city tier list is maintained by Finance and is visible in Compass. If a "
            "conference or client event makes a hotel above the limit unavoidable, the employee should attach "
            "the event rate to the approval request.",
            "The domestic meal allowance is 60 USD per day. The international meal allowance is 80 USD per day. "
            "The allowance covers breakfast, lunch and dinner and does not require itemised receipts, but "
            "alcohol is not reimbursable. A meal provided by a hotel, client or conference should be deducted "
            "from the allowance for that day.",
            "Ground transport should use public transport, a shuttle or a standard rideshare. A rideshare trip "
            "above 45 USD needs a receipt and a short explanation. Rental cars require prior approval and should "
            "be compact or mid-size unless a larger vehicle is needed for equipment or a group. Parking and tolls "
            "are reimbursable with receipts.",
            "Employees who use a personal car for business travel may claim 0.67 USD per mile. The claim must "
            "record the origin, destination, business purpose and total miles. Commuting miles are not "
            "reimbursable. The company does not reimburse fuel separately when the mileage rate is claimed.",
            "International travel requires travel insurance arranged by the company. Employees should check the "
            "policy before booking any activity that involves extreme sports, a rental motorcycle or travel "
            "against government advice. The insurance does not replace local health cover or a visa.",
            "A travel expense report is due within 30 days of the last day of the trip. Receipts are required "
            "for every item above 25 USD. Finance may reject a late report or ask for additional evidence. "
            "Repeated late reports are escalated to the department lead.",
            "Employees should keep personal travel separate from business travel. Extending a trip for personal "
            "reasons is allowed, but the company pays only the cost that would have been incurred for the "
            "business portion. Any change fee caused by personal travel is the employee's responsibility.",
        ],
    ),
    Section(
        title="7. Expense Limits, Approvals and Corporate Cards",
        filler_topic="expense review and approval",
        filler_count=8,
        paragraphs=[
            "A client dinner may cost up to 120 USD per person and requires pre-approval from the department "
            "lead. The approval should name the client, the business purpose and the expected number of "
            "attendees. Alcohol is not reimbursable. A dinner that exceeds the limit needs a written exception "
            "before the expense is submitted.",
            "Gifts to clients are limited to 75 USD per recipient per calendar year. Gifts to public officials "
            "are prohibited. Employees should record the recipient, value and business reason in ExpenseDesk. "
            "Cash gifts and gift cards are not permitted.",
            "A software subscription up to 100 USD per month can be approved by a manager. A subscription above "
            "100 USD per month or 500 USD per year requires director approval and a security review. The "
            "employee should confirm that the vendor does not train on company data and that single sign-on is "
            "available.",
            "Hardware purchases above 500 USD require an IT purchase order, even when the annual equipment "
            "reimbursement limit would cover the amount. The IT team checks compatibility, security and "
            "warranty. Employees should not order first and ask for approval later.",
            "Petty cash is limited to 100 USD per claim and is available only in offices with a petty cash "
            "custodian. The custodian records the receipt and the purpose. Petty cash should not be used for "
            "travel, client entertainment or equipment.",
            "The corporate card is the default payment method for approved business expenses. Employees should "
            "not use a personal card when a corporate card is available. Personal reimbursements are processed "
            "within ten business days after approval. A reimbursement submitted more than 60 days after the "
            "expense needs director approval.",
            "Expense fraud, duplicate claims and intentional misclassification are treated as serious "
            "misconduct. Finance compares claims with receipts, travel records and vendor data. An honest "
            "mistake should be corrected as soon as it is noticed; a correction made before an audit is not "
            "treated as fraud.",
        ],
    ),
    Section(
        title="8. Information Security and Incident Response",
        filler_topic="security access and incident handling",
        filler_count=10,
        paragraphs=[
            "Multi-factor authentication is required on every company account, including email, chat, code "
            "hosting and the people system. Employees should use the company password manager and should not "
            "store passwords in a browser, spreadsheet or note. A hardware security key is required for "
            "administrative access to production systems.",
            "Passwords must be at least 16 characters. A longer passphrase is preferred. Employees should not "
            "reuse a company password on a personal service. If a password is suspected to be exposed, the "
            "employee should change it immediately and report the event to the security team.",
            "A security incident must be reported within 1 hour of discovery. Employees should use the security "
            "hotline or the incident form in Helix. Examples include a lost laptop, a suspicious login prompt, "
            "a misdirected email with confidential data, malware, a tailgating attempt or a breach of a "
            "third-party service.",
            "A lost or stolen device must be reported within one hour so that IT can start a remote wipe and "
            "revoke sessions. Employees should not attempt to recover a device personally. If the device "
            "contains restricted data, the security team will decide whether a regulatory notification is "
            "required.",
            "Clear desk rules apply in every office. Employees should lock their screen when leaving a desk and "
            "should remove confidential papers at the end of the day. Lock screens automatically after five "
            "minutes of inactivity. A privacy screen is required when working on confidential material in a "
            "shared space.",
            "Employees must wear their badge visibly and must not hold a door open for someone who has not "
            "badged in. Visitors must be signed in and escorted. A lost badge should be reported to Facilities "
            "immediately. Tailgating, even with a polite intention, is a security incident.",
            "Restricted data may be stored only in approved systems. USB drives and personal cloud accounts are "
            "prohibited for company data. Confidential data should be shared through a link with an expiry date "
            "and the minimum necessary audience. Employees should check the recipient list before sending any "
            "file that contains personal or financial information.",
            "Security training is completed within 30 days of joining and every twelve months thereafter. "
            "Employees who fail two phishing simulations in a year must complete a short refresher. Completion "
            "is tracked in Lumen. Contractors must complete the same training before receiving production "
            "access.",
            "Data is classified as Public, Internal, Confidential or Restricted. Public data can be shared "
            "freely. Internal data is limited to employees and approved contractors. Confidential data requires "
            "a business need and encryption. Restricted data requires explicit approval from the data owner and "
            "is subject to the retention rules in Section 12.",
            "A security exception must be requested in writing and approved by the security lead. The exception "
            "records the risk, the compensating control and the expiry date. An exception is not a permanent "
            "waiver. The security team reviews open exceptions every quarter and closes any that are no longer "
            "needed.",
        ],
    ),
    Section(
        title="9. Training, Conferences and Professional Development",
        filler_topic="training requests and development planning",
        filler_count=8,
        paragraphs=[
            "The annual training budget is 1,500 USD per employee. The budget covers courses, certifications, "
            "books, workshops and conference tickets. Travel to a conference is claimed under the travel policy "
            "and does not count against the training budget. Unused training budget can be carried over up to "
            "500 USD into the next year.",
            "A course above 300 USD requires manager approval before booking. The approval should explain how "
            "the course relates to the employee's development plan and the team's needs. Finance checks that "
            "the vendor is legitimate and that the purchase does not duplicate an existing licence.",
            "Conference attendance requires manager approval and a short knowledge-sharing session within 14 "
            "days of returning. The session can be a written summary, a team talk or a recorded demo. The "
            "employee should include the main takeaways, any useful contacts and a recommendation about whether "
            "the team should attend next year.",
            "One attempt at a professional certification exam is reimbursed. A second attempt is reimbursed at "
            "50 percent if the employee shows that they completed the recommended preparation. A third attempt "
            "is not reimbursed. The certification must be relevant to the employee's current role or an "
            "approved development plan.",
            "Tuition assistance is available after one year of service, up to 5,000 USD per year. The course "
            "must be provided by an accredited institution and the employee must achieve at least a grade B or "
            "equivalent. The employee may be asked to repay part of the assistance if they leave within twelve "
            "months of completing the course.",
            "Employees receive five paid training days per year in addition to annual leave. Training days can "
            "be used for a course, a certification exam, a conference or a structured self-study plan approved "
            "by the manager. They cannot be accumulated beyond the end of the year without written approval.",
            "Mandatory security, privacy and anti-harassment training is separate from the training budget and "
            "must be completed by the stated deadline. Employees who miss a mandatory deadline lose access to "
            "production systems until the training is complete. Managers are responsible for monitoring "
            "completion in their team.",
        ],
    ),
    Section(
        title="10. Internal Support, Service Levels and Escalation",
        filler_topic="support requests and service levels",
        filler_count=8,
        paragraphs=[
            "The IT help desk, Helix, classifies requests by severity. A P1 incident has a first response target "
            "of 30 minutes and is worked continuously until service is restored. A P2 request has a first "
            "response target of four business hours. A P3 request has a target of two business days. These "
            "targets are response times, not guaranteed resolution times.",
            "A P1 incident is a complete outage of a critical service, a confirmed security breach or a "
            "situation that prevents a large group of employees from working. A P2 incident affects a team or a "
            "single critical function. A P3 request is a standard change, question or non-urgent fault. The "
            "person raising the request should choose the severity honestly; inflating severity delays real "
            "incidents.",
            "People Operations aims to respond to an HR ticket within two business days. Payroll questions "
            "submitted after the payroll cut-off may be handled in the next cycle. Employees should not send "
            "sensitive personal documents through chat; use the secure upload in Atlas.",
            "Facilities aims to respond to a standard request within one business day. An urgent safety or "
            "access issue has a two-hour response target. Employees should call the facilities duty phone for a "
            "flood, a lockout, a power failure or any situation that could injure someone.",
            "Finance processes a correctly submitted invoice within five business days. Reimbursements are "
            "processed within ten business days after approval. A payment run closes on Wednesday, so a payment "
            "approved after the cut-off may be included in the following week.",
            "Legal review of a standard contract takes three business days. A non-standard contract or a "
            "contract above 100,000 USD may take longer. Employees should send the full document, the "
            "counterparty name and the business context. Legal does not review a document that has not been "
            "approved by the budget owner.",
            "Procurement aims to complete a standard purchase within seven business days. A purchase that "
            "involves a new vendor, personal data or a security review may take longer. Employees should not "
            "sign a vendor agreement or promise a start date before Procurement confirms the order.",
            "If a service level is missed, the requester can escalate to the service owner named in Helix. The "
            "service owner should acknowledge the escalation within one business day and provide a revised "
            "estimate. Repeated misses are reviewed in the monthly service meeting and may lead to a recovery "
            "plan.",
        ],
    ),
    Section(
        title="11. Departmental Policies",
        filler_topic="departmental procedures and handoffs",
        filler_count=10,
        paragraphs=[
            "Engineering requires two approvals for every code change that reaches the main branch. One "
            "approval must come from a reviewer who is not the author. A change that touches authentication, "
            "payments or customer data also needs a security review. Production deploys are frozen on Friday "
            "after 14:00 local time unless an incident commander grants an exception.",
            "Every engineering incident that affects customers requires a written postmortem within five "
            "business days. The postmortem describes the impact, the timeline, the contributing factors and "
            "the actions that will reduce the chance of recurrence. It is blameless: the goal is to improve the "
            "system, not to assign personal fault.",
            "Sales discounts above 15 percent require approval from the sales director. A discount above 25 "
            "percent also requires Finance approval. The approval must be recorded in the customer record "
            "before the quote is sent. Sales representatives should update the customer relationship system "
            "within 24 hours of a meaningful customer interaction.",
            "Finance closes the monthly books within three business days. A late invoice or a missing receipt "
            "can delay the close, so teams should submit documents before the cut-off. Finance audits a sample "
            "of expense reports every quarter and reports recurring issues to department leads.",
            "People Operations aims to complete a background check within three business days after receiving "
            "the candidate's consent. Onboarding tasks are completed within five business days before the start "
            "date. Offboarding access is removed within two business days after the last working day, or "
            "immediately if the departure is for cause.",
            "Facilities manages desk bookings with a 48-hour booking window. A meeting room can be booked for "
            "up to 30 minutes without a calendar invite, but a longer booking must appear on the shared "
            "calendar. Parking permits cost 75 USD per month and are allocated by lottery when demand exceeds "
            "supply.",
            "Customer Support aims to send a first response within two hours during business hours. A P1 "
            "customer issue has a 30-minute first response target and a named incident owner. Support should "
            "not promise a fix time unless Engineering has confirmed it.",
            "A department can add a local procedure without changing this handbook, provided the procedure does "
            "not reduce a company-wide minimum. Local procedures are stored in the department space and "
            "reviewed by People Operations once a year. A local procedure that conflicts with this handbook is "
            "invalid to the extent of the conflict.",
        ],
    ),
    Section(
        title="12. Records, Privacy and Retention",
        filler_topic="records management and privacy requests",
        filler_count=8,
        paragraphs=[
            "Personnel records are retained for seven years after an employee leaves, unless a local law "
            "requires a longer period. Expense records are retained for seven years. Security incident logs are "
            "retained for twelve months, and access logs for production systems are retained for eighteen "
            "months.",
            "A data subject request must be acknowledged within five business days and completed within 30 "
            "days, unless a law allows an extension. Employees who receive a request should forward it to the "
            "privacy team immediately. They should not delete or alter records after a request is received.",
            "Confidential paper records must be shredded when no longer needed. Digital records must be deleted "
            "through the approved retention tool, not simply moved to a personal folder. Backups follow the "
            "same retention schedule and are included in the deletion process where technically possible.",
            "Employee monitoring is limited to what is necessary for security, legal compliance and service "
            "operation. The company does not read private messages or track location outside working time. "
            "Access to employee data is logged and reviewed quarterly by the privacy team.",
            "Privacy training is mandatory for every employee who handles personal data. The training covers "
            "data minimisation, lawful basis, retention and incident reporting. Employees should ask the "
            "privacy team before introducing a new tool that will process personal data.",
        ],
    ),
    Section(
        title="13. Policy Administration, Exceptions and Version History",
        filler_topic="policy exceptions and review",
        filler_count=8,
        paragraphs=[
            "An exception to this handbook must be requested in writing. The request should name the policy, "
            "the reason, the duration and the control that will reduce the risk. The department lead and People "
            "Operations must approve the exception. A security exception also needs the security lead.",
            "An exception is valid for no more than twelve months unless a law or a formal agreement requires a "
            "longer period. The owner must review the exception before it expires. An expired exception is not "
            "valid, even if nobody has reminded the owner.",
            "The version history records the date, the section, the change and the approver. Version 7.4 "
            "clarified the remote-work allowance, added the 48-hour desk booking window and aligned the "
            "security incident target with the current on-call process. Version 7.3 introduced the home office "
            "stipend.",
            "Employees who believe a policy is unclear, outdated or inconsistent should send a note to People "
            "Operations. The policy team reviews suggestions every quarter. A suggestion does not change the "
            "current policy until a new version is published.",
            "The handbook is available in the company knowledge base and in the people system. A printed copy "
            "is not controlled. If the two copies differ, the version in the knowledge base is authoritative.",
        ],
    ),
]


FILLER_TEMPLATES = [
    "A request that touches {topic} is recorded in {system} under reference {ref}. The {role} reviews the record at the next {cadence} meeting and confirms whether the {artifact} is complete.",
    "Where a {role} believes that {condition}, they must attach a short note to the {artifact}. The note names the {topic} owner and the date of the next review.",
    "The {team} keeps a copy of each {artifact} in {system} for {period}. Access is limited to the {role} and to members of the {team} who need it to complete the {process}.",
    "If the {process} cannot be completed within {sla}, the {role} sends an exception note to the {team}. The note explains the delay and the temporary control that applies until the {artifact} is approved.",
    "Managers should use the {form} when they need to change a {topic} arrangement. The change takes effect after the {role} records the approval and the employee receives written confirmation.",
    "The {team} reviews {topic} reports on a {cadence} basis. The review looks for missing {artifact} records, repeated exceptions and any pattern that suggests the process is unclear.",
    "Employees can ask the {team} for help with a {topic} question through {system}. The request should include the relevant {artifact} reference so the {role} can answer without asking for the same information twice.",
    "When a {topic} decision affects more than one team, the {role} adds the other team's lead to the {form}. The lead has {days} business days to comment before the decision is recorded.",
    "The {role} may ask for a second review when the {artifact} is incomplete or when the {topic} falls outside the standard limits. A second review does not change the original deadline unless the {team} says so in writing.",
    "A {topic} exception is valid for {months} months unless the {form} names a shorter period. The {role} must review the exception before it expires and then either renew it or close it.",
]


def _filler_values(rng: random.Random, section_index: int, clause_index: int) -> dict[str, str]:
    systems = ["Tempo", "ExpenseDesk", "Helix", "Atlas", "Compass", "Lumen", "Harbor", "Beacon"]
    roles = [
        "People Operations partner",
        "department lead",
        "finance controller",
        "security coordinator",
        "facilities coordinator",
        "IT service owner",
        "privacy lead",
        "programme manager",
    ]
    teams = [
        "People Operations team",
        "Finance team",
        "Security team",
        "Facilities team",
        "IT service team",
        "Privacy team",
        "Programme office",
    ]
    cadences = ["weekly", "monthly", "quarterly", "annual"]
    artifacts = [
        "approval form",
        "review sheet",
        "decision record",
        "checklist",
        "exception note",
        "handover note",
        "service ticket",
        "control log",
    ]
    processes = [
        "review",
        "approval",
        "handover",
        "reconciliation",
        "access check",
        "booking",
        "audit",
        "closure",
    ]
    forms = [
        "Atlas request form",
        "ExpenseDesk claim form",
        "Compass travel form",
        "Helix service form",
        "policy exception form",
        "access request form",
    ]
    conditions = [
        "the standard route would cause a delay",
        "the request involves restricted data",
        "the cost falls outside the published limit",
        "the usual approver is unavailable",
        "the arrangement affects another team",
        "the employee works from a different country",
    ]
    slas = ["two business days", "five business days", "ten business days", "one calendar month"]
    periods = ["two years", "three years", "five years", "seven years"]
    ref = f"LS-{section_index + 1:02d}{clause_index + 1:03d}"
    return {
        "topic": "",
        "system": rng.choice(systems),
        "role": rng.choice(roles),
        "team": rng.choice(teams),
        "cadence": rng.choice(cadences),
        "artifact": rng.choice(artifacts),
        "process": rng.choice(processes),
        "form": rng.choice(forms),
        "condition": rng.choice(conditions),
        "sla": rng.choice(slas),
        "period": rng.choice(periods),
        "ref": ref,
        "days": str(rng.choice([2, 3, 5, 10])),
        "months": str(rng.choice([6, 9, 12, 18])),
    }


def build_document(seed: int = SEED) -> tuple[str, dict]:
    rng = random.Random(seed)
    parts: list[str] = []
    section_meta: list[dict] = []
    filler_spans: list[dict] = []

    def add(text: str) -> None:
        parts.append(text)

    add(f"{COMPANY} Employee Policy Handbook")
    add(f"Version {VERSION} | Effective {EFFECTIVE} | Internal")
    add("")
    add(
        "This is a synthetic document created for a prompt-caching experiment. "
        "The company, systems, people and limits in it are fictional."
    )
    add("")

    for section_index, section in enumerate(SECTIONS):
        start = len("\n".join(parts)) + (1 if parts else 0)
        add(section.title)
        add("")
        for paragraph in section.paragraphs:
            add(paragraph)
            add("")
        for clause_index in range(section.filler_count):
            values = _filler_values(rng, section_index, clause_index)
            values["topic"] = section.filler_topic
            template = FILLER_TEMPLATES[clause_index % len(FILLER_TEMPLATES)]
            paragraph = template.format(**values)
            para_start = len("\n".join(parts)) + (1 if parts else 0)
            add(paragraph)
            add("")
            para_end = len("\n".join(parts))
            filler_spans.append(
                {
                    "section": section.title,
                    "start": para_start,
                    "end": para_end,
                    "text": paragraph,
                }
            )
        end = len("\n".join(parts))
        section_meta.append({"title": section.title, "start": start, "end": end})

    # Quick-reference tables add realistic structure and make some questions
    # easy to verify without relying on prose alone.
    add("Appendix A. Quick Reference Limits")
    add("")
    add("| Item | Limit | Notes |")
    add("| --- | --- | --- |")
    add("| Annual equipment reimbursement | 500 USD | Resets 1 January; receipts above 25 USD |")
    add("| Home office stipend | 750 USD | Once every three years; desk, chair, lighting |")
    add("| Annual leave | 24 days | Maximum carryover 5 days; use by 31 March |")
    add("| Sick leave | 10 days | Doctor's note after 3 consecutive days |")
    add("| Parental leave, primary caregiver | 18 weeks | Paid; within 12 months |")
    add("| Parental leave, secondary caregiver | 8 weeks | Paid; within 12 months |")
    add("| Bereavement leave, immediate family | 5 days | Paid |")
    add("| Hotel, Tier 1 city | 220 USD per night | Tier list in Compass |")
    add("| Hotel, Tier 2 city | 160 USD per night | Tier list in Compass |")
    add("| International meal allowance | 80 USD per day | Alcohol excluded |")
    add("| Client dinner | 120 USD per person | Pre-approval required |")
    add("| Annual training budget | 1,500 USD | Carryover up to 500 USD |")
    add("| Tuition assistance | 5,000 USD per year | After one year of service |")
    add("")
    add("Appendix B. Support Service Levels")
    add("")
    add("| Service | Target | Notes |")
    add("| --- | --- | --- |")
    add("| IT P1 first response | 30 minutes | Work continues until restored |")
    add("| IT P2 first response | 4 business hours | Team or critical function |")
    add("| IT P3 first response | 2 business days | Standard request |")
    add("| People Operations ticket | 2 business days | Secure upload in Atlas |")
    add("| Facilities standard request | 1 business day | Urgent safety issue: 2 hours |")
    add("| Invoice processing | 5 business days | Correctly submitted invoice |")
    add("| Legal standard contract | 3 business days | Full document required |")
    add("| Procurement standard purchase | 7 business days | New vendors may take longer |")
    add("")
    add("Appendix C. Glossary")
    add("")
    add("Business day: Monday to Friday, excluding public holidays at the employee's registered work location.")
    add("")
    add("Core hours: 10:00 to 15:00 local time, Monday to Thursday.")
    add("")
    add("Restricted data: data that requires an owner's explicit approval and the highest level of control.")
    add("")
    add("Service level: a target response time, not a guaranteed resolution time.")
    add("")
    add("Written approval: a decision recorded in the named system, not an informal chat message.")
    add("")
    add("End of handbook.")
    add("")

    text = "\n".join(parts)
    metadata = {
        "company": COMPANY,
        "version": VERSION,
        "effective": EFFECTIVE,
        "seed": seed,
        "sections": section_meta,
        "filler_spans": filler_spans,
        "synthetic": True,
    }
    return text, metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the synthetic policy handbook.")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out", type=Path, default=Path("data/reference_document.txt"))
    parser.add_argument("--metadata", type=Path, default=Path("data/document_metadata.json"))
    parser.add_argument(
        "--tokenizer", type=Path, default=Path("data/deepseek_tokenizer.json")
    )
    args = parser.parse_args()

    text, metadata = build_document(args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8", newline="\n")
    counter = TokenCounter(args.tokenizer)
    estimate = counter.estimate(text)
    metadata.update(
        {
            "path": str(args.out).replace("\\", "/"),
            "word_count": len(text.split()),
            "character_count": len(text),
            "estimated_tokens": estimate.count,
            "tokenizer": estimate.tokenizer,
            "tokenizer_exact": estimate.exact,
            "tokenizer_note": estimate.note,
            "sha256": sha256_text(text),
        }
    )
    write_json(args.metadata, metadata)
    print(
        json.dumps(
            {
                "path": str(args.out),
                "words": metadata["word_count"],
                "characters": metadata["character_count"],
                "estimated_tokens": metadata["estimated_tokens"],
                "tokenizer": metadata["tokenizer"],
                "sha256": metadata["sha256"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
