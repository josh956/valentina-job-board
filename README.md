# Valentina Job Board

Public deployment shell for a personal Streamlit job-review workspace.

Hosted app:
`https://vjob-board-ahcpbdqtx54nt2hrs4f5app.streamlit.app`

This repository contains only the browser interface and its JSON persistence
client. It does not contain job data, review notes, email credentials, recipient
addresses, crawler configuration, or generated exports.

The app reads and updates its runtime data in the separate private
`josh956/job-digest-data` repository through a fine-grained GitHub token stored
in Streamlit Community Cloud secrets.

## Entrypoint

```text
streamlit_app.py
```

## Streamlit Secrets

```toml
job_digest_github_token = "fine-grained-token-restricted-to-job-digest-data"
job_digest_data_repo = "josh956/job-digest-data"
job_digest_data_branch = "main"
```

The token must have read and write access to repository contents for
`josh956/job-digest-data` only. Never commit `.streamlit/secrets.toml`.

## Local Run

```bash
python3 -m pip install -r requirements.txt
streamlit run streamlit_app.py
```
