from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import os
from datetime import datetime
import re
from sqlalchemy import func
from datetime import datetime, timedelta

app = Flask(__name__)
app.secret_key = "secret123"  # session ke liye

# Database config
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(BASE_DIR, 'database.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# -----------------
# Database Models
# -----------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(50), nullable=False)  # 'admin' or 'employee'

class Medicine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    company = db.Column(db.String(100))
    category = db.Column(db.String(50))  # e.g., Tablet, Syrup, Injection, etc.
    batch_number = db.Column(db.String(50))
    expiry_date = db.Column(db.Date)
    cost_price = db.Column(db.Float, nullable=False)  # owner purchase price
    mrp = db.Column(db.Float, nullable=False)         # default selling price
    stock = db.Column(db.Integer, default=0)
    minimum_stock = db.Column(db.Integer, default=5)  # minimum stock threshold
    description = db.Column(db.Text)  # additional details about the medicine
    customer_prices = db.relationship("CustomerMedicinePrice", backref="medicine")

    @property
    def stock_status(self):
        if self.stock <= 0:
            return "out_of_stock"
        elif self.stock <= self.minimum_stock:
            return "low_stock"
        return "in_stock"

    @property
    def is_expiring_soon(self):
        if not self.expiry_date:
            return False
        days_until_expiry = (self.expiry_date - datetime.now().date()).days
        return 0 < days_until_expiry <= 90  # Warning for items expiring in 90 days

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(15), unique=True)
    address = db.Column(db.String(200))

class CustomerMedicinePrice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'))
    medicine_id = db.Column(db.Integer, db.ForeignKey('medicine.id'))
    price = db.Column(db.Float, nullable=False)  # custom price for this customer


class Bill(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(20), unique=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'))
    total_amount = db.Column(db.Float, nullable=False)
    paid_amount = db.Column(db.Float, default=0)
    date = db.Column(db.DateTime, default=datetime.utcnow)
    items = db.relationship("BillItem", backref="bill")
    customer = db.relationship("Customer", backref="bills")

    def generate_invoice_number(self):
        year = self.date.strftime('%Y')
        month = self.date.strftime('%m')
        # Get count of bills in current month
        count = Bill.query.filter(
            func.strftime('%Y-%m', Bill.date) == f"{year}-{month}"
        ).count()
        # Format: INV-YYYYMM-XXXX (e.g., INV-202509-0001)
        return f"INV-{year}{month}-{str(count + 1).zfill(4)}"

    @property
    def due_amount(self):
        return self.total_amount - self.paid_amount

    @property
    def status(self):
        if self.paid_amount >= self.total_amount:
            return "Paid"
        elif self.paid_amount > 0:
            return "Partial"
        return "Unpaid"

class BillItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bill.id'))
    medicine_id = db.Column(db.Integer, db.ForeignKey('medicine.id'))
    quantity = db.Column(db.Integer, nullable=False)
    price = db.Column(db.Float, nullable=False)
    medicine = db.relationship("Medicine", backref="bill_items")

# -----------------
# Routes
# -----------------
@app.route('/')
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("dashboard"))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == "POST":
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            session['role'] = user.role
            flash("Login Successful!", "success")
            return redirect(url_for("dashboard"))
        else:
            flash("Invalid Credentials", "danger")
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/dashboard')
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    role = session['role']
    return render_template("dashboard.html", role=role)

# -----------------
# Admin: Manage Staff Users
# -----------------


@app.route('/admin/reports')
def admin_reports():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))

    # Today and month
    today = datetime.utcnow().date()
    first_day_month = today.replace(day=1)

    # Daily sales
    daily_sales = db.session.query(func.sum(Bill.total_amount))\
        .filter(func.date(Bill.date) == today).scalar() or 0

    # Monthly sales
    monthly_sales = db.session.query(func.sum(Bill.total_amount))\
        .filter(func.date(Bill.date) >= first_day_month).scalar() or 0

    # Low stock medicines (<5 units)
    low_stock_meds = Medicine.query.filter(Medicine.stock < 5).all()

    return render_template("admin_reports.html",
                           daily_sales=daily_sales,
                           monthly_sales=monthly_sales,
                           low_stock_meds=low_stock_meds)


@app.route('/users')
def users():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    users = User.query.all()
    return render_template("users.html", users=users)

@app.route('/users/add', methods=['POST'])
def add_user():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    username = request.form['username']
    password = generate_password_hash(request.form['password'])
    role = request.form['role']
    new_user = User(username=username, password=password, role=role)
    db.session.add(new_user)
    db.session.commit()
    return redirect(url_for("users"))

@app.route('/users/delete/<int:id>')
def delete_user(id):
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    user = User.query.get(id)
    if user and user.role != "admin":  # safety: admin ko delete na kar sake
        db.session.delete(user)
        db.session.commit()
    return redirect(url_for("users"))



# -----------------
# Admin: Manage Customers
# -----------------
@app.route('/customers')
def customers():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    customers = Customer.query.all()
    return render_template("customers.html", customers=customers)


@app.route('/customers/add', methods=['POST'])
def add_customer():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))

    name = request.form['name'].strip()
    phone = request.form['phone'].strip()
    address = request.form['address'].strip()

    # Phone number validation
    # India 10 digit
    if not re.fullmatch(r'\d{10}', phone):
        flash("Phone number must be 10 digits (India)", "danger")
        return redirect(url_for("customers"))

    # Check if phone already exists
    if Customer.query.filter_by(phone=phone).first():
        flash("Customer with this phone number already exists", "danger")
        return redirect(url_for("customers"))

    new_cust = Customer(name=name, phone=phone, address=address)
    db.session.add(new_cust)
    db.session.commit()
    flash("Customer added successfully!", "success")
    return redirect(url_for("customers"))

@app.route('/customers/delete/<int:id>')
def delete_customer(id):
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    cust = Customer.query.get(id)
    if cust:
        db.session.delete(cust)
        db.session.commit()
    return redirect(url_for("customers"))



@app.route('/medicines')
def medicines():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))

    # Get analytics for medicines
    total_medicines = Medicine.query.count()
    total_stock_value = db.session.query(func.sum(Medicine.stock * Medicine.cost_price)).scalar() or 0
    total_potential_value = db.session.query(func.sum(Medicine.stock * Medicine.mrp)).scalar() or 0
    potential_profit = total_potential_value - total_stock_value
    
    # Expiring medicines (next 90 days)
    expiry_date_threshold = datetime.now().date() + timedelta(days=90)
    expiring_soon = Medicine.query.filter(
        Medicine.expiry_date <= expiry_date_threshold,
        Medicine.expiry_date > datetime.now().date()
    ).count()

    # Stock statistics
    out_of_stock = Medicine.query.filter(Medicine.stock <= 0).count()
    low_stock = Medicine.query.filter(
        Medicine.stock > 0,
        Medicine.stock <= Medicine.minimum_stock
    ).count()

    # Category-wise distribution
    category_distribution = db.session.query(
        Medicine.category,
        func.count(Medicine.id),
        func.sum(Medicine.stock * Medicine.cost_price)
    ).group_by(Medicine.category).all()

    # Most and least moving items (based on sales in last 30 days)
    thirty_days_ago = datetime.now() - timedelta(days=30)
    moving_items = db.session.query(
        Medicine.id,
        Medicine.name,
        func.sum(BillItem.quantity).label('total_sold')
    ).join(BillItem).join(Bill).filter(
        Bill.date >= thirty_days_ago
    ).group_by(Medicine.id).order_by(func.sum(BillItem.quantity).desc()).limit(5).all()

    # Get search and filter parameters
    search = request.args.get('search', '').strip()
    sort_by = request.args.get('sort', 'name')
    category = request.args.get('category')
    stock_status = request.args.get('stock_status')
    
    # Base query
    query = Medicine.query

    # Apply search if provided
    if search:
        query = query.filter(
            db.or_(
                Medicine.name.ilike(f'%{search}%'),
                Medicine.company.ilike(f'%{search}%'),
                Medicine.batch_number.ilike(f'%{search}%')
            )
        )

    # Apply category filter
    if category:
        query = query.filter(Medicine.category == category)

    # Apply stock status filter
    if stock_status:
        if stock_status == 'low_stock':
            query = query.filter(Medicine.stock <= Medicine.minimum_stock)
        elif stock_status == 'out_of_stock':
            query = query.filter(Medicine.stock <= 0)

    # Apply sorting
    if sort_by == 'name':
        query = query.order_by(Medicine.name)
    elif sort_by == 'stock':
        query = query.order_by(Medicine.stock)
    elif sort_by == 'expiry':
        query = query.order_by(Medicine.expiry_date)

    # Get unique categories for filter dropdown
    categories = db.session.query(Medicine.category).distinct().all()
    categories = [c[0] for c in categories if c[0]]  # Remove None values

    medicines = query.all()
    return render_template(
        "view_medicines.html",
        medicines=medicines,
        search=search,
        sort_by=sort_by,
        category=category,
        categories=categories,
        stock_status=stock_status,
        # Analytics data
        total_medicines=total_medicines,
        total_stock_value=total_stock_value,
        total_potential_value=total_potential_value,
        potential_profit=potential_profit,
        expiring_soon=expiring_soon,
        out_of_stock=out_of_stock,
        low_stock=low_stock,
        category_distribution=category_distribution,
        moving_items=moving_items
    )

@app.route('/medicines/add', methods=['GET', 'POST'])
def add_medicine():
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    
    if request.method == 'GET':
        categories = db.session.query(Medicine.category).distinct().all()
        categories = [c[0] for c in categories if c[0]]
        return render_template('add_medicine.html', categories=categories)

    try:
        # Check for duplicate medicine
        name = request.form['name']
        company = request.form['company']
        batch_number = request.form['batch_number']

        # Check for exact duplicate
        existing_med = Medicine.query.filter_by(
            name=name,
            company=company,
            batch_number=batch_number
        ).first()

        if existing_med:
            flash(f"A medicine with the same name, company and batch number already exists!", "danger")
            return redirect(url_for("add_medicine"))

        # Check for similar names to prevent typos
        similar_meds = Medicine.query.filter(Medicine.name.ilike(f"%{name}%")).all()
        if similar_meds:
            similar_names = ", ".join([med.name for med in similar_meds])
            if not request.form.get('confirm_similar'):
                flash(f"Similar medicines found: {similar_names}. Please confirm if you want to add anyway.", "warning")
                return redirect(url_for("add_medicine"))

        category = request.form['category']
        expiry_date = datetime.strptime(request.form['expiry_date'], '%Y-%m-%d').date() if request.form['expiry_date'] else None
        cost_price = float(request.form['cost_price'])
        mrp = float(request.form['mrp'])
        stock = int(request.form['stock'])
        minimum_stock = int(request.form.get('minimum_stock', 5))
        description = request.form.get('description', '')

        # Validate prices
        if mrp < cost_price:
            flash("MRP cannot be less than cost price!", "danger")
            return redirect(url_for("add_medicine"))

        # Validate expiry date
        if expiry_date and expiry_date <= datetime.now().date():
            flash("Expiry date must be in the future!", "danger")
            return redirect(url_for("add_medicine"))

        new_med = Medicine(
            name=name,
            company=company,
            category=category,
            batch_number=batch_number,
            expiry_date=expiry_date,
            cost_price=cost_price,
            mrp=mrp,
            stock=stock,
            minimum_stock=minimum_stock,
            description=description
        )
        db.session.add(new_med)
        db.session.commit()
        flash("Medicine added successfully!", "success")
        return redirect(url_for("medicines"))
    except ValueError as e:
        flash(f"Error adding medicine: {str(e)}", "danger")
    except Exception as e:
        flash("Error adding medicine. Please check all fields and try again.", "danger")
    
    return redirect(url_for("add_medicine"))

@app.route('/medicines/edit/<int:id>', methods=['GET', 'POST'])
def edit_medicine(id):
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))

    medicine = Medicine.query.get_or_404(id)
    
    if request.method == 'GET':
        categories = db.session.query(Medicine.category).distinct().all()
        categories = [c[0] for c in categories if c[0]]
        return render_template('add_medicine.html', medicine=medicine, categories=categories)

    try:
        # Update medicine details
        medicine.name = request.form['name']
        medicine.company = request.form['company']
        medicine.category = request.form['category']
        medicine.batch_number = request.form['batch_number']
        medicine.expiry_date = datetime.strptime(request.form['expiry_date'], '%Y-%m-%d').date() if request.form['expiry_date'] else None
        medicine.cost_price = float(request.form['cost_price'])
        medicine.mrp = float(request.form['mrp'])
        medicine.minimum_stock = int(request.form.get('minimum_stock', 5))
        medicine.description = request.form.get('description', '')

        # Validate prices
        if medicine.mrp < medicine.cost_price:
            flash("MRP cannot be less than cost price!", "danger")
            return redirect(url_for("edit_medicine", id=id))

        # Validate expiry date
        if medicine.expiry_date and medicine.expiry_date <= datetime.now().date():
            flash("Expiry date must be in the future!", "danger")
            return redirect(url_for("edit_medicine", id=id))

        db.session.commit()
        flash("Medicine updated successfully!", "success")
        return redirect(url_for("medicines"))
    except ValueError as e:
        flash(f"Error updating medicine: {str(e)}", "danger")
    except Exception as e:
        flash("Error updating medicine. Please check all fields and try again.", "danger")
    
    return redirect(url_for("edit_medicine", id=id))

@app.route('/medicines/delete/<int:id>')
def delete_medicine(id):
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    med = Medicine.query.get(id)
    if med:
        db.session.delete(med)
        db.session.commit()
    return redirect(url_for("medicines"))

@app.route('/medicines/check_duplicate', methods=['POST'])
def check_medicine_duplicate():
    if "user_id" not in session or session['role'] != "admin":
        return {"error": "Unauthorized"}, 401

    name = request.json.get('name', '').strip()
    company = request.json.get('company', '').strip()
    batch_number = request.json.get('batch_number', '').strip()
    current_id = request.json.get('current_id')  # For edit mode

    # Check for exact duplicate
    query = Medicine.query.filter(
        Medicine.name == name,
        Medicine.company == company,
        Medicine.batch_number == batch_number
    )
    
    if current_id:
        query = query.filter(Medicine.id != current_id)
    
    exact_duplicate = query.first()

    # Check for similar names
    similar_query = Medicine.query.filter(Medicine.name.ilike(f"%{name}%"))
    if current_id:
        similar_query = similar_query.filter(Medicine.id != current_id)
    similar_medicines = similar_query.all()

    return {
        "exact_duplicate": bool(exact_duplicate),
        "similar_medicines": [
            {"id": med.id, "name": med.name, "company": med.company, "batch_number": med.batch_number}
            for med in similar_medicines
        ]
    }

@app.route('/medicines/update_stock/<int:id>', methods=['POST'])
def update_medicine_stock(id):
    if "user_id" not in session or session['role'] != "admin":
        return redirect(url_for("dashboard"))
    
    med = Medicine.query.get(id)
    if med:
        try:
            new_stock = int(request.form['stock'])
            if new_stock >= 0:
                med.stock = new_stock
                db.session.commit()
                flash(f"Stock updated successfully for {med.name}!", "success")
            else:
                flash("Stock cannot be negative!", "danger")
        except ValueError:
            flash("Invalid stock value!", "danger")
    
    return redirect(url_for("medicines"))


@app.route('/billing', methods=['GET', 'POST'])
def billing():
    if "user_id" not in session:
        return redirect(url_for("login"))

    customers = Customer.query.all()
    medicines = Medicine.query.all()

    # Preload customer-specific prices
    customer_prices = {}
    for med in medicines:
        customer_prices[med.id] = {}
        for cp in med.customer_prices:
            customer_prices[med.id][cp.customer_id] = cp.price

    if request.method == "POST":
        customer_id = int(request.form['customer'])
        med_ids = request.form.getlist('medicine')
        quantities = request.form.getlist('quantity')
        prices = request.form.getlist('price')

        # Get paid amount from form
        paid_amount = float(request.form.get('paid_amount', 0))

        new_bill = Bill(customer_id=customer_id, total_amount=0, paid_amount=paid_amount)
        db.session.add(new_bill)
        db.session.commit()
        
        # Generate and set invoice number after commit (to get the ID)
        new_bill.invoice_number = new_bill.generate_invoice_number()
        db.session.commit()

        total = 0
        for i in range(len(med_ids)):
            med = Medicine.query.get(int(med_ids[i]))
            qty = int(quantities[i])
            price = float(prices[i])

            if med and qty > 0 and med.stock >= qty:
                med.stock -= qty
                item = BillItem(
                    bill_id=new_bill.id,
                    medicine_id=med.id,
                    quantity=qty,
                    price=price
                )
                db.session.add(item)
                total += price * qty

                # Update or create customer-specific price
                cust_price = CustomerMedicinePrice.query.filter_by(
                    customer_id=customer_id,
                    medicine_id=med.id
                ).first()
                if cust_price:
                    cust_price.price = price
                else:
                    db.session.add(CustomerMedicinePrice(
                        customer_id=customer_id,
                        medicine_id=med.id,
                        price=price
                    ))

        new_bill.total_amount = total
        db.session.commit()

        flash(f"Bill #{new_bill.id} created successfully! Total: ₹{total}", "success")
        return redirect(url_for("view_bill", bill_id=new_bill.id))

    return render_template("billing.html", customers=customers, medicines=medicines, customer_prices=customer_prices)


@app.route('/bill/<int:bill_id>')
def view_bill(bill_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    bill = Bill.query.get_or_404(bill_id)
    customer = Customer.query.get(bill.customer_id)
    return render_template("view_bill.html", bill=bill, customer=customer)

@app.route('/bills')
def view_bills():
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Get search query
    search = request.args.get('search', '').strip()
    
    # Base query
    query = Bill.query.join(Customer)

    # Apply search if provided
    if search:
        query = query.filter(
            db.or_(
                Customer.name.ilike(f'%{search}%'),
                Customer.phone.ilike(f'%{search}%')
            )
        )

    # Order by status (unpaid first) and then by date
    query = query.order_by(
        db.case(
            (Bill.paid_amount < Bill.total_amount, 1),
            else_=2
        ),
        Bill.date.desc()
    )

    bills = query.all()
    return render_template("bills.html", bills=bills, search=search)

@app.route('/bill/<int:bill_id>/update_payment', methods=['POST'])
def update_payment(bill_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    bill = Bill.query.get_or_404(bill_id)
    amount = float(request.form.get('amount', 0))
    
    if amount < 0:
        flash("Amount cannot be negative", "danger")
    elif amount > bill.due_amount:
        flash("Payment amount cannot exceed due amount", "danger")
    else:
        bill.paid_amount += amount
        db.session.commit()
        flash("Payment updated successfully", "success")
    
    return redirect(url_for('view_bills'))


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        # Default admin create (sirf pehli baar)
        if not User.query.filter_by(username="admin").first():
            admin_user = User(
                username="admin",
                password=generate_password_hash("admin123"),
                role="admin"
            )
            db.session.add(admin_user)
            db.session.commit()
    app.run(debug=True)
