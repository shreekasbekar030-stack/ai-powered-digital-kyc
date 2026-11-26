# Savings-account KYC checklist

## Documents

The applicant provides a PAN image, one identity document, a straight selfie, and a second frame. The identity document may be a passport, a driving licence, a voter ID, or an Aadhaar card. Aadhaar is stored as the last four digits.

## Auto-approve gates

Auto-approve happens only when every gate passes: image quality, document type, the confirmed fields, PAN format, name agreement, date of birth, expiry, address, a passing liveness check, and a strong face band. A weak, uncertain, or inconclusive face band stays with a person. The vision face fallback cannot auto-approve.

## Human decision

Only a person may end a case as declined. Rules can withhold approval. They cannot end the case. The model does not choose the final human outcome.

## Demo limits

This demo does not call UIDAI, NSDL, CKYC, or a core banking system. It does not open a bank account. Approval only records an account-opening flag.
