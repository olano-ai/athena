---
name: meta.repair_output
version: "1.0"
status: active
tier: T2
output_schema: (the failing call's schema)
inputs: [previous output, validation errors]
eval_suite: none
owner: cchacons
---
Your previous reply did not match the required JSON schema.

Validation errors:
{{ errors }}

Your previous reply:
{{ previous }}

Reply again with only the corrected JSON object. Keep every value that was valid, fix only what the errors name, and do not add commentary.
