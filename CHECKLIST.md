# Quick Setup Checklist

## ✅ Step-by-Step Configuration

### 1. **Environment File Setup**

```bash
# File created: .env
# All necessary environment variables are already templated
# You just need to fill in the actual values
```

### 2. **Database Configuration**

Fill in these values in `.env`:

```
DB_HOST=localhost           # Your MySQL server address
DB_USER=root                # Your MySQL username
DB_PASSWORD=***FILL_THIS*** # Your MySQL password (CRITICAL!)
DB_NAME=chat_app            # Database name (don't change if not needed)
```

**Verify MySQL Connection:**

```bash
mysql -u root -p
# Enter your password, then type: EXIT
```

### 3. **Flask Secret Key**

Generate and add to `.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Copy the output to `.env`:

```
SECRET_KEY=<paste_generated_key_here>
```

### 4. **Groq API Key**

Get your API key from: **https://console.groq.com/keys**

Add to `.env`:

```
GROQ_API_KEY=gsk_your_key_here
```

### 5. **Install Dependencies**

```bash
pip install -r requirements.txt
# or if using poetry:
poetry install
```

### 6. **Initialize Database (if needed)**

```bash
mysql -u root -p chat_app < schema_full.sql
```

### 7. **Run Application**

```bash
# Method 1: Direct Python
python app.py

# Method 2: Poetry
poetry run python app.py

# Method 3: With debug mode
export FLASK_DEBUG=true
python app.py
```

Access at: **http://localhost:5000**

---

## 🔍 Key Environment Variables

| Variable       | Purpose          | Example       | Required |
| -------------- | ---------------- | ------------- | -------- |
| `DB_HOST`      | MySQL server     | localhost     | ✅       |
| `DB_USER`      | MySQL username   | root          | ✅       |
| `DB_PASSWORD`  | MySQL password   | your_password | ✅       |
| `DB_NAME`      | Database name    | chat_app      | ✅       |
| `SECRET_KEY`   | Flask encryption | hex_string    | ✅       |
| `GROQ_API_KEY` | LLM API key      | gsk_xxx       | ✅       |
| `FLASK_DEBUG`  | Debug mode       | false         | ❌       |
| `PORT`         | Server port      | 5000          | ❌       |

---

## 🛠 Troubleshooting

### Error: "Access denied for user 'root'@'localhost' (using password: NO)"

- **Cause:** `DB_PASSWORD` is not set
- **Fix:**
  1. Open `.env`
  2. Check `DB_PASSWORD` line
  3. Make sure it has your actual MySQL password
  4. Restart the app

### Error: "GROQ_API_KEY env var not set"

- **Cause:** Missing Groq API key
- **Fix:**
  1. Get key from https://console.groq.com/keys
  2. Add to `.env`: `GROQ_API_KEY=your_key`
  3. Restart the app

### Error: "Port 5000 already in use"

- **Fix:** Change in `.env`: `PORT=5001`

### App starts but shows login page

- **This is normal!**
- Register a new account first
- Use the credentials to sign in

---

## ✨ What's Been Set Up

✅ **`.env` file** - Configuration template (fill in values)
✅ **`.env.example`** - Reference template  
✅ **`.gitignore`** - Prevents .env from being committed
✅ **`SETUP.md`** - Detailed setup documentation
✅ **`app.py` updated** - Now loads .env file automatically
✅ **`db.py` fixed** - Database connection no longer uses hardcoded password

---

## 📝 Files Modified

1. **app.py** - Added `load_dotenv()` at startup
2. **db.py** - Fixed password default from "root" to ""
3. **Created .env** - Main configuration file
4. **Created .env.example** - Template for reference
5. **Created .gitignore** - Security protection
6. **Created SETUP.md** - Full setup guide
7. **Created CHECKLIST.md** - This file

---

## 🚀 Ready?

When your `.env` file is properly filled with credentials:

```bash
python app.py
```

The application should start without "Access denied" errors! 🎉

---

## 💡 Pro Tips

- **Keep `.env` safe** - It contains sensitive credentials
- **Use strong passwords** - Especially in production
- **Generate `SECRET_KEY`** - Don't use default values
- **Test database connection** first before running app
- **Check logs** - Look for helpful error messages

---

For detailed information, see `SETUP.md`
