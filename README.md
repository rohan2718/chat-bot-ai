# Nexus AI - Chat Bot Application

A production-hardened AI chat application built with Flask, featuring dataset integration, LLM powered conversations, and comprehensive user management.

## 🎯 Features

### Chat System

- 💬 Real-time chat with AI (powered by Groq LLM)
- 📁 Multiple chat history management
- 🔄 Chat regeneration (re-answer questions)
- 📊 Chat analytics and export
- 🖼️ Image analysis support

### Dataset Integration

- 📈 CSV/Excel dataset upload and analysis
- 🔍 Natural language querying on datasets
- 📊 Advanced analytics and insights
- 📥 Dataset versioning and management
- 🔗 Context-aware LLM responses

### User Management

- 👤 User authentication with email/password
- 🔐 Two-Factor Authentication (2FA) with TOTP
- 👥 Workspace collaboration
- 📋 Team member invitations
- 🔑 API key management

### File Support

- 📄 PDF text extraction
- 📝 Word document (.docx) extraction
- 📊 CSV/Excel processing
- 🖼️ Image analysis

### Admin Features

- 📊 User and usage statistics
- 💳 Plan management (Free/Pro/Enterprise)
- 👨‍💼 User administration dashboard
- 🔍 System monitoring

## 🛠 Tech Stack

### Backend

- **Framework:** Flask 3.0+
- **Database:** MySQL with connection pooling
- **Authentication:** Flask-Login + PyOTP (2FA)
- **LLM:** Groq API for AI responses
- **Data Processing:** Pandas, NumPy
- **API Security:** CSRF protection, API key authentication

### Frontend

- **Templates:** Jinja2 HTML templates
- **Styling:** Custom CSS
- **JavaScript:** Vanilla JS for interactivity
- **Markdown:** Server-side markdown rendering

### DevOps

- **Server:** Gunicorn + Flask
- **Package Manager:** pip / Poetry
- **Database Migrations:** Manual SQL scripts
- **Environment Management:** python-dotenv

## 📋 Prerequisites

- Python 3.9+
- MySQL 8.0+
- Groq API account (free)
- ~200MB disk space for uploads

## 🚀 Quick Start

### 1. Clone and Setup

```bash
cd Chat_bot
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
# Copy example to actual config
cp .env.example .env

# Edit .env with your values:
# - DB_PASSWORD: Your MySQL password
# - GROQ_API_KEY: From https://console.groq.com/keys
# - SECRET_KEY: Generate with: python -c "import secrets; print(secrets.token_hex(32))"
nano .env
```

### 3. Setup Database

```bash
# Create database
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS chat_app;"

# Load schema
mysql -u root -p chat_app < schema_full.sql
```

### 4. Run Application

```bash
python app.py
```

App runs at: **http://localhost:5000**

## 📚 Documentation

- **[SETUP.md](SETUP.md)** - Detailed setup guide
- **[CHECKLIST.md](CHECKLIST.md)** - Quick reference checklist
- **[.env.example](.env.example)** - Environment variable reference

## 📁 Project Structure

```
Chat_bot/
├── app.py                    # Main Flask application
├── db.py                     # Database connection & pooling
├── auth.py                   # User authentication
├── llm_client.py             # Groq LLM integration
├── datasets.py               # Dataset management
├── usage.py                  # Usage tracking & quotas
├── workspaces.py             # Workspace management
├── api_keys.py               # API key management
├── utils.py                  # Utility functions
├── schema_full.sql           # Database schema
├── requirements.txt          # Python dependencies
├── pyproject.toml            # Poetry configuration
├── .env                      # Configuration (DO NOT COMMIT)
├── .env.example              # Environment template
├── .gitignore                # Git ignore rules
├── static/                   # Static assets (CSS, images, JS)
├── templates/                # HTML templates
│   ├── index.html           # Main chat interface
│   ├── datasets.html        # Dataset management
│   ├── analytics.html       # Analytics dashboard
│   ├── settings.html        # User settings
│   ├── admin.html           # Admin dashboard
│   └── ...
├── uploads/                  # User uploaded files
└── __pycache__/              # Python cache (generated)
```

## 🔑 Environment Variables

### Required

- `DB_HOST` - MySQL server address (default: localhost)
- `DB_USER` - MySQL username (default: root)
- `DB_PASSWORD` - MySQL password (NO DEFAULT - must be set)
- `GROQ_API_KEY` - Groq API key (get from https://console.groq.com)
- `SECRET_KEY` - Flask session encryption key (generate new for production)

### Optional

- `DB_NAME` - Database name (default: chat_app)
- `PORT` - Server port (default: 5000)
- `FLASK_DEBUG` - Debug mode (default: false)
- `UPLOAD_FOLDER` - Upload directory (default: uploads)
- `MAX_UPLOAD_MB` - Max file size (default: 200)

See `.env.example` for all available variables.

## 🔐 Security

- **Passwords:** Encrypted with Werkzeug
- **Sessions:** CSRF protected
- **Database:** Connection pooling, parameterized queries
- **API Keys:** Hashed in database
- **2FA:** TOTP-based (Google Authenticator compatible)
- **Secrets:** Environment variables (never hardcoded)

⚠️ **Important:**

- Never commit `.env` file
- Use strong passwords in production
- Regenerate `SECRET_KEY` for each deployment
- Enable HTTPS in production
- Keep dependencies updated

## 📊 API Endpoints

### Public API (requires API key)

- `GET /api/v1/datasets` - List user's datasets
- `POST /api/v1/datasets/<id>/query` - Query dataset with natural language
- `GET /api/v1/analytics/<id>` - Get dataset analytics

### Chat API

- `POST /api/send` - Send message
- `POST /api/send-file` - Send file
- `POST /api/regenerate` - Regenerate last response
- `GET /api/chats` - Get chat list
- `GET /api/chat-messages/<chat_id>` - Get chat messages

## 🐛 Troubleshooting

### Database Error: "Access denied for user 'root'@'localhost' (using password: NO)"

1. Check `.env` has `DB_PASSWORD` set
2. Verify MySQL service is running
3. Test with: `mysql -u root -p`

### LLM Error: "GROQ_API_KEY not set"

1. Get key from https://console.groq.com/keys
2. Add to `.env`: `GROQ_API_KEY=your_key`
3. Restart application

### Port already in use

1. Change in `.env`: `PORT=5001`
2. Or kill process: `lsof -ti:5000 | xargs kill -9`

See [SETUP.md](SETUP.md#troubleshooting) for more solutions.

## 📦 Dependencies

See `requirements.txt` for full list. Key packages:

- Flask 3.0+ - Web framework
- mysql-connector-python - Database driver
- groq - LLM API client
- pandas - Data processing
- pyotp - 2FA implementation
- markdown - Text rendering

## 🚀 Deployment

### Heroku

```bash
heroku create your-app-name
git push heroku main
heroku addons:create cleardb:ignite  # MySQL
heroku config:set SECRET_KEY=your_key
```

### Railway

```bash
railway link
railway up
```

### DigitalOcean

See [SETUP.md](SETUP.md#production-settings) for detailed guide.

## 📝 Future Enhancements

- [ ] Real-time WebSocket chat
- [ ] Voice/audio message support
- [ ] Advanced search with Elasticsearch
- [ ] Project/folder organization
- [ ] Collaborative datasets
- [ ] LLM model selection
- [ ] Advanced analytics/reporting
- [ ] Email notifications

## 🤝 Contributing

1. Create feature branch: `git checkout -b feature/amazing-feature`
2. Commit changes: `git commit -m "Add amazing feature"`
3. Push to branch: `git push origin feature/amazing-feature`
4. Open Pull Request

## 📄 License

This project is proprietary. All rights reserved.

## 👨‍💼 Support

For issues or questions:

1. Check [SETUP.md](SETUP.md)
2. Review error messages in logs
3. Verify environment configuration

## 🎓 Learning Resources

- [Flask Documentation](https://flask.palletsprojects.com/)
- [Groq API Docs](https://console.groq.com/docs)
- [MySQL Documentation](https://dev.mysql.com/doc/)
- [Python Best Practices](https://pep8.org/)

---

**Happy Coding!** 🎉

For detailed setup instructions, see [SETUP.md](SETUP.md) or [CHECKLIST.md](CHECKLIST.md)
