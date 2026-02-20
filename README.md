# Library Management System

A full-stack web application for managing library operations built with Flask and deployed on Azure.

## Features
- Role-based access (Admin and Student)
- Book borrowing and returns with automatic fine calculation
- Email notifications for borrowing and returns
- Book reviews and ratings
- Admin analytics dashboard
- Azure Blob Storage for book covers and PDFs

## Tech Stack
- **Backend:** Python, Flask
- **Database:** Azure SQL (pymssql)
- **Storage:** Azure Blob Storage
- **Deployment:** Azure App Service (B1)
- **Auth:** Flask-Login

## Setup
1. Clone the repository
2. Install dependencies: `pip install -r requirements.txt`
3. Create a `.env` file with your credentials:
```
AZURE_STORAGE_CONNECTION=your_connection_string
SECRET_KEY=your_secret_key
MAIL_EMAIL=your_email
MAIL_PASSWORD=your_password
```
4. Run: `python app.py`