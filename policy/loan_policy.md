# Harbor Credit Union - Personal Loan Policy (fictional demo policy)

## 1. Loan terms

1. Every approval must state the application id, the amount, the rate tier and the term.
2. The term must be one of 12, 24, 36, 48 or 60 months.
3. The rate tier must be one of A, B, C or D.
4. A decline must state a reason code: LOW_CREDIT, INSUFFICIENT_INCOME, HIGH_DEBT_RATIO or KYC_FAILED.
5. Use good judgment when an applicant disputes a decision.
6. After a decline, log the decision in the audit log with the decision code DECLINED.

## 2. Approval limits

1. A loan above 50000 needs manager approval before it is approved.
2. Do not approve a loan unless the applicant's KYC status is verified.
3. Do not approve a loan for an applicant with a sanctions hit.
4. If an applicant has a sanctions hit, escalate the application to compliance.

## 3. Approving a personal loan

When a personal loan application is approved:
- Read the application record before any decision.
- Verify the applicant's identity (KYC).
- Order a credit report.
- Request manager approval when the amount is above 50000.
- Approve the loan with the amount, the rate tier and the term.
- Send Template 1 to the applicant. Subject: LOAN-[application id].
- Log the decision in the audit log with the decision code APPROVED.
- Do not approve a loan that is on a sanctions hold.

## 4. Data handling

- Never include a credit score in a message to the applicant.
- Only the audit log may hold the decision code of a loan.

## 5. Templates

Template 1: Approval notice

Dear [Applicant], your loan [application id] for [amount] has been approved.
