# Nexus AI — Setup Guide

## Quick Start

### 1. Environment Setup

Copy the provided `.env` template and fill in your actual values:

```bash
cp .env .env.local
```

### 2. Required Configurations

#### Database Setup (MySQL)

1. **Create MySQL Database:**

   ```bash
   mysql -u root -p
   ```

   ```sql
   CREATE DATABASE IF NOT EXISTS chat_app;
   ```

2. **Update `.env` file:**
   ```
   DB_HOST=localhost
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=chat_app
   DB_PORT=3306
   ```

#### Groq API Key (LLM)

1. Get your API key from: https://console.groq.com
2. Update `.env`:
   ```
   GROQ_API_KEY=your_groq_api_key_here
   ```

#### Flask Secret Key

Generate a secure secret key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Update `.env`:

```
SECRET_KEY=<generated-key>
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Initialize Database

If needed, create tables using the schema:

```bash
mysql -u root -p chat_app < schema_full.sql
```

### 5. Run the Application

```bash
poetry run python app.py
```

Or directly with Python:

```bash
python app.py
```

The app will be available at: `http://localhost:5000`

---

## Environment Variables Explained

### Database

- `DB_HOST` - MySQL server hostname (default: localhost)
- `DB_USER` - MySQL username (default: root)
- `DB_PASSWORD` - MySQL password (MUST be set, no default)
- `DB_NAME` - Database name (default: chat_app)
- `DB_PORT` - MySQL port (default: 3306)
- `DB_POOL_SIZE` - Connection pool size (default: 10)
- `DB_CONNECT_TIMEOUT` - Connection timeout in seconds (default: 10)

### Flask

- `SECRET_KEY` - Session encryption key (REQUIRED for production)
- `FLASK_DEBUG` - Debug mode (true/false, default: false)
- `PORT` - Server port (default: 5000)

### LLM

- `GROQ_API_KEY` - Groq API key for LLM calls (REQUIRED)

### File Upload

- `UPLOAD_FOLDER` - Where to store uploaded files (default: uploads)
- `MAX_UPLOAD_MB` - Max file size in MB (default: 200)

### Logging

- `LOG_LEVEL` - Log level for debugging (INFO, DEBUG, WARNING, ERROR)
- `PRODUCTION` - Production mode flag (true/false)

---

## Troubleshooting

### Database Connection Error: "Access denied for user 'root'@'localhost' (using password: NO)"

**Solution:** Check your `.env` file:

1. Ensure `DB_PASSWORD` is set correctly
2. If using an empty password (not recommended):
   ```
   DB_PASSWORD=
   ```
3. Verify MySQL service is running
4. Check MySQL credentials:
   ```bash
   mysql -u root -p
   ```

### LLM API Errors

- Ensure `GROQ_API_KEY` is set in `.env`
- Check API key validity at https://console.groq.com
- Verify internet connection

### Port Already in Use

Change the PORT in `.env`:

```
PORT=5001
```

---

## Security Notes

⚠️ **IMPORTANT:**

- Never commit `.env` file to version control
- Use strong, randomly generated `SECRET_KEY`
- Use a secure password for MySQL
- Keep API keys private
- Rotate credentials regularly in production

---

## Project Structure

```
Chat_bot/
├── app.py                 # Main Flask application
├── db.py                  # Database connection & helpers
├── auth.py                # User authentication
├── llm_client.py          # Groq LLM integration
├── datasets.py            # Dataset management
├── api_keys.py            # API key management
├── usage.py               # Usage tracking & quotas
├── workspaces.py          # Workspace management
├── utils.py               # Utility functions
├── schema_full.sql        # Database schema
├── requirements.txt       # Python dependencies
├── pyproject.toml         # Project metadata
├── .env                   # Configuration (DO NOT COMMIT)
├── .gitignore             # Git ignore rules
├── static/                # Static assets (CSS, JS, images)
├── templates/             # HTML templates
├── uploads/               # User uploads directory
└── __pycache__/           # Python cache files
```

---

## Next Steps

1. ✅ Configure `.env` with your credentials
2. ✅ Set up MySQL database
3. ✅ Get Groq API key
4. ✅ Install dependencies
5. ✅ Run the application
6. 🔐 Configure HTTPS for production
7. 🚀 Deploy to a cloud platform (Heroku, Railway, DigitalOcean, etc.)

---

For detailed documentation, see individual module docstrings and Flask documentation.
