from app import app, db, User
from werkzeug.security import generate_password_hash

def init_db():
    with app.app_context():
        # Create all tables
        db.create_all()

        # Create default admin user if it doesn't exist
        if not User.query.filter_by(username="admin").first():
            admin_user = User(
                username="admin",
                password=generate_password_hash("admin123"),
                role="admin"
            )
            db.session.add(admin_user)
            db.session.commit()
            print("Created default admin user")

if __name__ == "__main__":
    print("Initializing database...")
    init_db()
    print("Database initialization completed!")