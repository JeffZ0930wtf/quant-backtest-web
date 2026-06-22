# Development Setup

## Python

This project uses Python 3.10 on this machine:

```text
C:\Users\赵一洲\AppData\Local\Programs\Python\Python310
```

Because the Windows username contains non-ASCII characters, the normal `venv`
launcher may write an invalid interpreter path. This machine uses an ASCII
junction as a stable launcher path:

```text
D:\Desktop\backtrade\python310-link -> C:\Users\赵一洲\AppData\Local\Programs\Python\Python310
```

Create the virtual environment:

```powershell
& 'D:\Desktop\backtrade\python310-link\python.exe' -m virtualenv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
python -m pip install -r requirements-dev.txt
```

For an exact package reproduction of this machine, use:

```powershell
python -m pip install -r requirements-lock.txt
```

## Configuration

Copy the templates and fill local secrets/paths:

```powershell
Copy-Item .env.example .env
Copy-Item config/settings.example.toml config/settings.toml
```

Do not commit `.env` or `config/settings.toml`.

## Data

Do not store large market data in Git. Configure `QUANT_DATA_DIR` or
`config/settings.toml` to point to a cloud-synced data directory.

Recommended rule: only one computer should run data sync jobs at a time.
