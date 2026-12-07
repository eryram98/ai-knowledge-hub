# Corpus manifest

Every document in `data/corpus/<kb_id>/` must be public and listed here. The files
themselves are git-ignored; this list lets anyone rebuild the corpus by downloading
from the URLs.

| Title | File | URL | KB | Downloaded on |
|---|---|---|---|---|
| Raspberry Pi Pico Datasheet | `hw_datasheets/pico-datasheet.pdf` | https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf | hw_datasheets | 2026-10-20 |
| Raspberry Pi Pico 2 Datasheet (RP-008299-DS-3) | `hw_datasheets/RP-008299-DS-3-pico-2-datasheet.pdf` | https://pip-assets.raspberrypi.com/categories/1005-raspberry-pi-pico-2/documents/RP-008299-DS-3-pico-2-datasheet.pdf | hw_datasheets | 2026-10-22 |
| Raspberry Pi Pico W Datasheet (RP-008312-DS-2) | `hw_datasheets/RP-008312-DS-2-pico-w-datasheet.pdf` | | hw_datasheets | 2026-10-22 |
| Raspberry Pi 5 Product Brief (RP-008348-DS-8) | `hw_datasheets/RP-008348-DS-8-raspberry-pi-5-product-brief.pdf` | | hw_datasheets | 2026-10-22 |
| RP2040 Datasheet (RP-008371-DS-1) | `hw_datasheets/RP-008371-DS-1-rp2040-datasheet.pdf` | https://pip.raspberrypi.com/documents/RP-008371-DS | hw_datasheets | 2026-10-22 |
| Raspberry Pi Microcontrollers Product Guide (RP-009950-MM-1) | `hw_datasheets/RP-009950-MM-1-Raspberry Pi Microcontrollers product guide.pdf` | https://pip-assets.raspberrypi.com/categories/1358-product-guides/documents/RP-009950-MM-1-Raspberry%20Pi%20Microcontrollers%20product%20guide.pdf | hw_datasheets | 2026-10-22 |
| Procedures for Obtaining Access to User Data (Process_UserData) | `it_policies/Process_UserData.pdf` | https://atlas.utdallas.edu/TDClient/30/Portal/KB/ArticleDet?ID=368 | it_policies | 2026-10-22 |
| Policies Pyramid: Policy, Standards, Procedures, Guidelines (policiespyramidnew) | `it_policies/policiespyramidnew.pdf` | https://infosecurity.utdallas.edu/information-hub/policies-standards-procedures-and-guidelines | it_policies | 2026-10-22 |
| UTDBP3096 Information Security and Acceptable Use Policy (policy-utdbp3096) | `it_policies/policy-utdbp3096.pdf` | https://policy.utdallas.edu/utdbp3096 | it_policies | 2026-10-22 |

URLs left blank are unknown: fill them in from where each file was downloaded. The policy files
are UT Dallas documents (the text names UT Dallas and its Information Security Office).

URL check (2026-12-01, from the files' own text and link annotations, no web lookup):
- RP2040 Datasheet: verified. Both `pico-datasheet.pdf` (page 4) and the Pico W datasheet (page 4)
  link "RP2040 Datasheet" to `https://pip.raspberrypi.com/documents/RP-008371-DS`. The file itself
  is no longer in `data/corpus/` (the dev DB was rebuilt without it on 2026-10-22).
- Still blank, with a likely URL that nothing in the files confirms (check the site, then fill in):
  - Pico W datasheet: `https://pip.raspberrypi.com/documents/RP-008312-DS`, by the pattern the sibling
    datasheets use for each other. The file doesn't link to itself.
  - Raspberry Pi 5 product brief: the file links only to `https://pip.raspberrypi.com/`.

URL check (2026-12-06, web lookup by Ethan):
- Pico 2 datasheet and Microcontrollers product guide: verified, the file itself on `pip-assets.raspberrypi.com`.
- `policy-utdbp3096.pdf`: verified, the UTDBP3096 page on UT Dallas Policy Navigator (the PDF was printed from it).
- `Process_UserData.pdf`: the web version of the same procedure (UT Dallas Atlas knowledge base article 368),
  not the PDF itself.
- `policiespyramidnew.pdf`: the UT Dallas Information Security page on policies, standards, procedures and
  guidelines, likely where the PDF came from; not confirmed to host the PDF.

Not indexed: `RP-008348-DS-8-raspberry-pi-5-product-brief.pdf` (52.9 MB) is over the 25 MB upload
limit (`INGESTION_MAX_FILE_SIZE_MB`) and was rejected with `file_too_large` on 2026-10-22.
