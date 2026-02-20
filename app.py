from flask import Flask, render_template, request, redirect, url_for, flash, send_file
from flask_mail import Mail, Message
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from azure.storage.blob import BlobServiceClient
from datetime import datetime, timedelta
import pymssql
import os
import uuid
from dotenv import load_dotenv
from io import BytesIO

import os

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "fallback-secret-key")
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = os.getenv('MAIL_EMAIL')
app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.getenv('MAIL_EMAIL')
mail = Mail(app)

def send_email(to, subject, body):
    try:
        msg = Message(subject, recipients=[to], html=body)
        mail.send(msg)
    except Exception as e:
        print(f'Email error: {e}')

def get_db():
    return pymssql.connect(
        server=os.getenv('DB_SERVER'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_NAME'),
        tds_version='7.4'
    )

blob_service = BlobServiceClient.from_connection_string(os.getenv("AZURE_STORAGE_CONNECTION"))

def upload_blob(file, container, filename):
    client = blob_service.get_blob_client(container=container, blob=filename)
    client.upload_blob(file, overwrite=True, max_concurrency=4, timeout=300)
    return filename

def download_blob(container, filename):
    client = blob_service.get_blob_client(container=container, blob=filename)
    data = client.download_blob().readall()
    return BytesIO(data)

login_manager = LoginManager(app)
login_manager.login_view = "login"

class User(UserMixin):
    def __init__(self, id, name, email, role):
        self.id = id
        self.name = name
        self.email = email
        self.role = role

@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT UserID, Name, Email, Role FROM Users WHERE UserID = %s", user_id)
    row = cursor.fetchone()
    conn.close()
    if row:
        return User(row[0], row[1], row[2], row[3])
    return None

@app.route("/")
def index():
    return redirect(url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT UserID, Name, Email, Role, PasswordHash FROM Users WHERE Email = %s", email)
        row = cursor.fetchone()
        conn.close()
        if row and check_password_hash(row[4], password):
            user = User(row[0], row[1], row[2], row[3])
            login_user(user)
            return redirect(url_for("admin_dashboard") if user.role == "admin" else url_for("student_dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = request.form["password"]
        role = request.form.get("role", "student")
        hashed = generate_password_hash(password)
        student_doc_name = None
        if "student_doc" in request.files and request.files["student_doc"].filename:
            file = request.files["student_doc"]
            ext = os.path.splitext(secure_filename(file.filename))[1]
            student_doc_name = f"{uuid.uuid4()}{ext}"
            upload_blob(file, "student-docs", student_doc_name)
        try:
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO Users (Name, Email, PasswordHash, Role, StudentIDDoc) VALUES (%s, %s, %s, %s, %s)",
                (name, email, hashed, role, student_doc_name)
            )
            conn.commit()
            conn.close()
            flash("Account created! Please login.", "success")
            send_email(email, "Welcome to LibraryMS! 📚", f"""
<div style='font-family:Georgia,serif;max-width:500px;margin:auto;background:#13131a;color:#e8e0d0;padding:32px;border-radius:10px'>
<h2 style='color:#c9a96e;font-size:1.6rem'>Welcome to LibraryMS, {name}!</h2>
<p>Your account has been created successfully.</p>
<a href='https://libraryms2026-bfftadcthdexfsgd.centralindia-01.azurewebsites.net/login' style='background:#c9a96e;color:#1a1208;padding:10px 24px;border-radius:6px;text-decoration:none;font-weight:bold'>Login Now</a>
<p style='color:#7a7590;font-size:0.85rem;margin-top:24px'>LibraryMS — Your Digital Library</p>
</div>""")
            return redirect(url_for("login"))
        except Exception as e:
            flash(f"Error: {str(e)}", "danger")
    return render_template("register.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

@app.route("/admin")
@login_required
def admin_dashboard():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM Books")
    total_books = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Users WHERE Role = 'student'")
    total_students = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Borrowings WHERE Status = 'active'")
    active_borrows = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Fines WHERE Paid = 0")
    unpaid_fines = cursor.fetchone()[0]
    cursor.execute("""
        SELECT CAST(BorrowDate AS DATE) as d, COUNT(*)
        FROM Borrowings
        WHERE BorrowDate >= DATEADD(day, -30, GETDATE())
        GROUP BY CAST(BorrowDate AS DATE) ORDER BY d
    """)
    borrow_rows = cursor.fetchall()
    borrow_dates = [str(r[0]) for r in borrow_rows]
    borrow_counts = [r[1] for r in borrow_rows]
    cursor.execute("SELECT Genre, COUNT(*) FROM Books WHERE Genre IS NOT NULL GROUP BY Genre")
    genre_rows = cursor.fetchall()
    genre_labels = [r[0] for r in genre_rows]
    genre_counts = [r[1] for r in genre_rows]
    cursor.execute("""
        SELECT TOP 5 bk.Title, COUNT(*) as cnt
        FROM Borrowings b JOIN Books bk ON b.BookID = bk.BookID
        GROUP BY bk.Title ORDER BY cnt DESC
    """)
    top_rows = cursor.fetchall()
    top_book_labels = [r[0][:20] for r in top_rows]
    top_book_counts = [r[1] for r in top_rows]
    cursor.execute("""
        SELECT TOP 5 bk.Title, AVG(CAST(r.Rating AS FLOAT)) as avg_rating
        FROM Reviews r JOIN Books bk ON r.BookID = bk.BookID
        GROUP BY bk.Title ORDER BY avg_rating DESC
    """)
    rating_rows = cursor.fetchall()
    rating_labels = [r[0][:20] for r in rating_rows]
    rating_values = [round(r[1], 1) for r in rating_rows]
    conn.close()
    return render_template("admin/dashboard.html",
        total_books=total_books, total_students=total_students,
        active_borrows=active_borrows, unpaid_fines=unpaid_fines,
        borrow_dates=borrow_dates, borrow_counts=borrow_counts,
        genre_labels=genre_labels, genre_counts=genre_counts,
        top_book_labels=top_book_labels, top_book_counts=top_book_counts,
        rating_labels=rating_labels, rating_values=rating_values)

@app.route("/admin/books")
@login_required
def admin_books():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM Books ORDER BY AddedAt DESC")
    books = cursor.fetchall()
    conn.close()
    return render_template("admin/books.html", books=books)

@app.route("/admin/add_book", methods=["GET", "POST"])
@login_required
def add_book():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    if request.method == "POST":
        title = request.form["title"]
        author = request.form["author"]
        genre = request.form["genre"]
        isbn = request.form["isbn"]
        copies = int(request.form["copies"])
        cover_name = None
        pdf_name = None
        if "cover" in request.files and request.files["cover"].filename:
            file = request.files["cover"]
            ext = os.path.splitext(secure_filename(file.filename))[1]
            cover_name = f"{uuid.uuid4()}{ext}"
            upload_blob(file, "book-covers", cover_name)
        if "pdf" in request.files and request.files["pdf"].filename:
            file = request.files["pdf"]
            pdf_name = f"{uuid.uuid4()}.pdf"
            upload_blob(file, "ebooks", pdf_name)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO Books (Title, Author, Genre, ISBN, TotalCopies, AvailableCopies, CoverImagePath, PDFPath) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (title, author, genre, isbn, copies, copies, cover_name, pdf_name)
        )
        conn.commit()
        conn.close()
        flash("Book added successfully!", "success")
        return redirect(url_for("admin_books"))
    return render_template("admin/add_book.html")

@app.route("/admin/edit_book/<int:book_id>", methods=["GET", "POST"])
@login_required
def edit_book(book_id):
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    if request.method == "POST":
        title = request.form["title"]
        author = request.form["author"]
        genre = request.form["genre"]
        isbn = request.form["isbn"]
        copies = int(request.form["copies"])
        cover_name = request.form.get("existing_cover") or None
        pdf_name = request.form.get("existing_pdf") or None
        if "cover" in request.files and request.files["cover"].filename:
            file = request.files["cover"]
            ext = os.path.splitext(secure_filename(file.filename))[1]
            cover_name = f"{uuid.uuid4()}{ext}"
            upload_blob(file, "book-covers", cover_name)
        if "pdf" in request.files and request.files["pdf"].filename:
            file = request.files["pdf"]
            pdf_name = f"{uuid.uuid4()}.pdf"
            upload_blob(file, "ebooks", pdf_name)
        cursor.execute(
            "UPDATE Books SET Title=%s, Author=%s, Genre=%s, ISBN=%s, TotalCopies=%s, CoverImagePath=%s, PDFPath=%s WHERE BookID=%s",
            (title, author, genre, isbn, copies, cover_name, pdf_name, book_id)
        )
        conn.commit()
        conn.close()
        flash("Book updated successfully!", "success")
        return redirect(url_for("admin_books"))
    cursor.execute("SELECT * FROM Books WHERE BookID = %s", book_id)
    book = cursor.fetchone()
    conn.close()
    return render_template("admin/edit_book.html", book=book)

@app.route("/admin/delete_book/<int:book_id>")
@login_required
def delete_book(book_id):
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM Books WHERE BookID = %s", book_id)
    conn.commit()
    conn.close()
    flash("Book deleted.", "info")
    return redirect(url_for("admin_books"))

@app.route("/admin/borrowings")
@login_required
def admin_borrowings():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT b.BorrowID, u.Name, bk.Title, b.BorrowDate, b.DueDate, b.ReturnDate, b.Status, b.FineAmount
        FROM Borrowings b
        JOIN Users u ON b.UserID = u.UserID
        JOIN Books bk ON b.BookID = bk.BookID
        ORDER BY b.BorrowDate DESC
    """)
    borrowings = cursor.fetchall()
    conn.close()
    return render_template("admin/borrowings.html", borrowings=borrowings)

@app.route("/admin/return/<int:borrow_id>")
@login_required
def return_book(borrow_id):
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT DueDate, UserID, BookID FROM Borrowings WHERE BorrowID = %s", borrow_id)
    row = cursor.fetchone()
    due_date, user_id, book_id = row[0], row[1], row[2]
    today = datetime.now()
    fine = 0
    if today > due_date:
        days_late = (today - due_date).days
        fine = days_late * 5
    cursor.execute(
        "UPDATE Borrowings SET ReturnDate = %s, Status = 'returned', FineAmount = %s WHERE BorrowID = %s",
        (today, fine, borrow_id)
    )
    cursor.execute("UPDATE Books SET AvailableCopies = AvailableCopies + 1 WHERE BookID = %s", book_id)
    if fine > 0:
        cursor.execute("INSERT INTO Fines (BorrowID, UserID, Amount) VALUES (%s, %s, %s)", (borrow_id, user_id, fine))
    conn.commit()
    conn.close()
    flash(f"Book returned. Fine: ₹{fine}", "info")
    return redirect(url_for("admin_borrowings"))

@app.route("/admin/users")
@login_required
def admin_users():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT UserID, Name, Email, Role, CreatedAt FROM Users ORDER BY CreatedAt DESC")
    users = cursor.fetchall()
    conn.close()
    return render_template("admin/users.html", users=users)

@app.route("/admin/fines")
@login_required
def admin_fines():
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT f.FineID, u.Name, bk.Title, f.Amount, f.Paid, f.CreatedAt
        FROM Fines f
        JOIN Users u ON f.UserID = u.UserID
        JOIN Borrowings b ON f.BorrowID = b.BorrowID
        JOIN Books bk ON b.BookID = bk.BookID
        ORDER BY f.CreatedAt DESC
    """)
    fines = cursor.fetchall()
    conn.close()
    return render_template("admin/fines.html", fines=fines)

@app.route("/admin/pay_fine/<int:fine_id>")
@login_required
def pay_fine(fine_id):
    if current_user.role != "admin":
        return redirect(url_for("student_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE Fines SET Paid = 1 WHERE FineID = %s", fine_id)
    conn.commit()
    conn.close()
    flash("Fine marked as paid.", "success")
    return redirect(url_for("admin_fines"))

@app.route("/student")
@login_required
def student_dashboard():
    if current_user.role == "admin":
        return redirect(url_for("admin_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT b.BorrowID, bk.Title, bk.Author, b.BorrowDate, b.DueDate, b.Status, bk.PDFPath
        FROM Borrowings b JOIN Books bk ON b.BookID = bk.BookID
        WHERE b.UserID = %s AND b.Status = 'active'
    """, current_user.id)
    active = cursor.fetchall()
    cursor.execute("SELECT SUM(Amount) FROM Fines WHERE UserID = %s AND Paid = 0", current_user.id)
    fine_total = cursor.fetchone()[0] or 0
    cursor.execute("SELECT COUNT(*) FROM Borrowings WHERE UserID = %s", current_user.id)
    total_borrowed = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Reviews WHERE UserID = %s", current_user.id)
    total_reviews = cursor.fetchone()[0]
    cursor.execute("""
        SELECT TOP 3 bk.Title, bk.Author, b.ReturnDate, b.FineAmount
        FROM Borrowings b JOIN Books bk ON b.BookID = bk.BookID
        WHERE b.UserID = %s AND b.Status = 'returned'
        ORDER BY b.ReturnDate DESC
    """, current_user.id)
    recent_returned = cursor.fetchall()
    conn.close()
    return render_template("student/dashboard.html", active=active, fine_total=fine_total,
        total_borrowed=total_borrowed, total_reviews=total_reviews, recent_returned=recent_returned)

@app.route("/student/return/<int:borrow_id>", methods=["POST"])
@login_required
def student_return_book(borrow_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT DueDate, BookID FROM Borrowings WHERE BorrowID = %s AND UserID = %s", (borrow_id, current_user.id))
    row = cursor.fetchone()
    if not row:
        flash("Borrowing not found.", "danger")
        return redirect(url_for("student_dashboard"))
    due_date, book_id = row[0], row[1]
    today = datetime.now()
    fine = 0
    if today > due_date:
        days_late = (today - due_date).days
        fine = days_late * 5
    cursor.execute(
        "UPDATE Borrowings SET ReturnDate = %s, Status = 'returned', FineAmount = %s WHERE BorrowID = %s",
        (today, fine, borrow_id)
    )
    cursor.execute("UPDATE Books SET AvailableCopies = AvailableCopies + 1 WHERE BookID = %s", book_id)
    if fine > 0:
        cursor.execute("INSERT INTO Fines (BorrowID, UserID, Amount) VALUES (%s, %s, %s)", (borrow_id, current_user.id, fine))
    action = request.form.get("action", "return_only")
    rating = int(request.form.get("rating", 0))
    review_text = request.form.get("review_text", "").strip()
    if action == "return_with_review" and rating > 0:
        cursor.execute(
            "INSERT INTO Reviews (BookID, UserID, Rating, ReviewText) VALUES (%s, %s, %s, %s)",
            (book_id, current_user.id, rating, review_text or None)
        )
    conn.commit()
    conn.close()
    try:
        conn3 = get_db()
        cur3 = conn3.cursor()
        cur3.execute("SELECT Name, Email FROM Users WHERE UserID = %s", current_user.id)
        u3 = cur3.fetchone()
        cur3.execute("SELECT Title FROM Books WHERE BookID = %s", book_id)
        bk3 = cur3.fetchone()
        conn3.close()
        fine_msg = f"<p style='color:#e05c5c'>⚠️ Late fine: <strong>₹{fine}</strong></p>" if fine > 0 else "<p style='color:#5cb88a'>✅ No fine — returned on time!</p>"
        send_email(u3[1], f"Book Returned: {bk3[0]}", f"""
<div style='font-family:Georgia,serif;max-width:500px;margin:auto;background:#13131a;color:#e8e0d0;padding:32px;border-radius:10px'>
<h2 style='color:#c9a96e'>Book Returned!</h2>
<p>Hi {u3[0]}, you returned <strong>{bk3[0]}</strong>.</p>
{fine_msg}
</div>""")
    except Exception as e:
        print(f"Return email error: {e}")
    flash("Book returned successfully!" if fine == 0 else f"Book returned. Late fine: ₹{fine}", "info")
    return redirect(url_for("student_dashboard"))

@app.route("/student/browse")
@login_required
def browse_books():
    search = request.args.get("search", "")
    genre = request.args.get("genre", "")
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT Genre FROM Books WHERE Genre IS NOT NULL ORDER BY Genre")
    genres = [row[0] for row in cursor.fetchall()]
    if search and genre:
        cursor.execute("SELECT * FROM Books WHERE (Title LIKE %s OR Author LIKE %s) AND Genre = %s",
                       (f"%{search}%", f"%{search}%", genre))
    elif search:
        cursor.execute("SELECT * FROM Books WHERE Title LIKE %s OR Author LIKE %s OR Genre LIKE %s",
                       (f"%{search}%", f"%{search}%", f"%{search}%"))
    elif genre:
        cursor.execute("SELECT * FROM Books WHERE Genre = %s", genre)
    else:
        cursor.execute("SELECT * FROM Books ORDER BY AddedAt DESC")
    books = cursor.fetchall()
    conn.close()
    return render_template("student/browse.html", books=books, search=search, genres=genres, selected_genre=genre)

@app.route("/student/book/<int:book_id>")
@login_required
def book_detail(book_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM Books WHERE BookID = %s", book_id)
    book = cursor.fetchone()
    cursor.execute("""
        SELECT u.Name, r.Rating, r.ReviewText, r.CreatedAt
        FROM Reviews r JOIN Users u ON r.UserID = u.UserID
        WHERE r.BookID = %s ORDER BY r.CreatedAt DESC
    """, book_id)
    reviews = cursor.fetchall()
    cursor.execute("SELECT AVG(CAST(Rating AS FLOAT)) FROM Reviews WHERE BookID = %s", book_id)
    avg_row = cursor.fetchone()
    avg_rating = avg_row[0] if avg_row[0] else None
    cursor.execute("SELECT COUNT(*) FROM Borrowings WHERE UserID = %s AND BookID = %s", (current_user.id, book_id))
    already_borrowed = cursor.fetchone()[0] > 0
    cursor.execute("SELECT COUNT(*) FROM Reviews WHERE UserID = %s AND BookID = %s", (current_user.id, book_id))
    user_reviewed = cursor.fetchone()[0] > 0
    conn.close()
    return render_template("student/book_detail.html", book=book, reviews=reviews,
                           avg_rating=avg_rating, already_borrowed=already_borrowed,
                           user_reviewed=user_reviewed)

@app.route("/student/review/<int:book_id>", methods=["POST"])
@login_required
def add_review(book_id):
    rating = int(request.form["rating"])
    review_text = request.form.get("review_text", "").strip()
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO Reviews (BookID, UserID, Rating, ReviewText) VALUES (%s, %s, %s, %s)",
        (book_id, current_user.id, rating, review_text or None)
    )
    conn.commit()
    conn.close()
    flash("Review submitted!", "success")
    return redirect(url_for("book_detail", book_id=book_id))

@app.route("/student/borrow/<int:book_id>")
@login_required
def borrow_book(book_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT AvailableCopies FROM Books WHERE BookID = %s", book_id)
    row = cursor.fetchone()
    if not row or row[0] < 1:
        flash("No copies available.", "danger")
        return redirect(url_for("browse_books"))
    due = datetime.now() + timedelta(days=14)
    cursor.execute(
        "INSERT INTO Borrowings (UserID, BookID, DueDate) VALUES (%s, %s, %s)",
        (current_user.id, book_id, due)
    )
    cursor.execute("UPDATE Books SET AvailableCopies = AvailableCopies - 1 WHERE BookID = %s", book_id)
    conn.commit()
    conn.close()
    try:
        conn2 = get_db()
        cur2 = conn2.cursor()
        cur2.execute("SELECT Name, Email FROM Users WHERE UserID = %s", current_user.id)
        u = cur2.fetchone()
        cur2.execute("SELECT Title, Author FROM Books WHERE BookID = %s", book_id)
        bk = cur2.fetchone()
        conn2.close()
        send_email(u[1], f"Book Borrowed: {bk[0]} 📖", f"""
<div style='font-family:Georgia,serif;max-width:500px;margin:auto;background:#13131a;color:#e8e0d0;padding:32px;border-radius:10px'>
<h2 style='color:#c9a96e'>Book Borrowed!</h2>
<p>Hi {u[0]}, you borrowed <strong>{bk[0]}</strong> by {bk[1]}.</p>
<p>📅 <strong>Due:</strong> {due.strftime("%d %B %Y")}</p>
<p style='color:#e05c5c'>₹5/day late fee applies.</p>
</div>""")
    except Exception as e:
        print(f"Borrow email error: {e}")
    flash("Book borrowed! Due in 14 days.", "success")
    return redirect(url_for("student_dashboard"))

@app.route("/student/history")
@login_required
def borrow_history():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT bk.Title, bk.Author, b.BorrowDate, b.DueDate, b.ReturnDate, b.Status, b.FineAmount
        FROM Borrowings b JOIN Books bk ON b.BookID = bk.BookID
        WHERE b.UserID = %s ORDER BY b.BorrowDate DESC
    """, current_user.id)
    history = cursor.fetchall()
    conn.close()
    return render_template("student/history.html", history=history)

@app.route("/file/cover/<filename>")
def serve_cover(filename):
    data = download_blob("book-covers", filename)
    ext = filename.rsplit(".", 1)[-1].lower()
    mime = "image/jpeg" if ext in ["jpg", "jpeg"] else "image/png"
    return send_file(data, mimetype=mime)

@app.route("/file/ebook/<filename>")
@login_required
def serve_ebook(filename):
    data = download_blob("ebooks", filename)
    return send_file(data, mimetype="application/pdf", download_name=filename)

@app.route("/student/profile", methods=["GET", "POST"])
@login_required
def student_profile():
    if current_user.role == "admin":
        return redirect(url_for("admin_dashboard"))
    conn = get_db()
    cursor = conn.cursor()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "change_password":
            old_pw = request.form.get("old_password")
            new_pw = request.form.get("new_password")
            cursor.execute("SELECT PasswordHash FROM Users WHERE UserID = %s", current_user.id)
            row = cursor.fetchone()
            if check_password_hash(row[0], old_pw):
                cursor.execute("UPDATE Users SET PasswordHash = %s WHERE UserID = %s",
                               (generate_password_hash(new_pw), current_user.id))
                conn.commit()
                flash("Password updated successfully!", "success")
            else:
                flash("Current password is incorrect.", "danger")
        conn.close()
        return redirect(url_for("student_profile"))
    cursor.execute("SELECT UserID, Name, Email, Role, CreatedAt FROM Users WHERE UserID = %s", current_user.id)
    user = cursor.fetchone()
    cursor.execute("SELECT COUNT(*) FROM Borrowings WHERE UserID = %s", current_user.id)
    total_borrowed = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Borrowings WHERE UserID = %s AND Status = 'active'", current_user.id)
    active_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM Reviews WHERE UserID = %s", current_user.id)
    review_count = cursor.fetchone()[0]
    cursor.execute("SELECT SUM(Amount) FROM Fines WHERE UserID = %s AND Paid = 0", current_user.id)
    fines = cursor.fetchone()[0] or 0
    conn.close()
    return render_template("student/profile.html", user=user,
        total_borrowed=total_borrowed, active_count=active_count,
        review_count=review_count, fines=fines)

if __name__ == "__main__":
    app.run(debug=True)