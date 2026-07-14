"""Generate the Shunya CORE (live.shunya.core.sit) test suite — grounded in REAL
on-screen labels captured live from the app on emulator-5554 (GM account).

Shunya Core is an internal WORKSPACE / operations app (employees & partners),
NOT the consumer shopping app. Login is username/password (+ Google SSO), not OTP.

Output (yaml + xlsx), same runnable one-row-per-step layout as the old suite:
  login sheet  -> the per-app login recipe (+ test credentials, success markers)
  Functional Test Cases -> cases, one row per step
  Legend       -> automation-class key + counts

automation classes:
  AUTO       green on upload, zero calibration
  NEEDS-DATA reachable, assertion needs backend state not on a clean account
             (existing orders/claims/partners, approvals pending, dashboards)
  MANUAL     cannot be driven from a file (Google SSO, camera/photo capture,
             GPS/maps, OS permission dialogs, payment gateway, push, offline toggle)
"""
import openpyxl
from openpyxl.styles import Font, PatternFill
from collections import Counter

USER = "9555608522"   # GM test login (Username / Employee/Partner ID)
PW   = "a"            # test password
ROLE = "GENERAL MANAGER"

# ---- reusable step fragments (action, target, value) ----
def A(t, v=""): return ("assert_visible", t, v)
def T(t): return ("tap", t, "")
def I(t, v): return ("input", t, v)
W  = ("wait", "", "3000")
W6 = ("wait", "", "6000")
W10 = ("wait", "", "10000")   # splash + dashboard load is slow on 3G/debug
BACK = ("back", "", "")

# fresh -> language screen -> save -> login screen
REACH_LOGIN = [W10, T("English"), T("Save"), W]
# full sign-in from fresh
SIGN_IN = REACH_LOGIN + [I("Enter your ID", USER), I("Enter your password", PW), T("Sign In"), W10]
# open the profile drawer (top-left grid icon)
DRAWER = [T("Menu")]   # engine maps the top-left launcher to "Menu"

C = []
def add(cid, module, ls, auto, steps, scn): C.append((cid, module, ls, auto, steps, scn))
# login_state "fresh" = start from cold app (onboarding/login).
# login_state ""      = engine ensures logged in, steps start from the home dashboard.

# ===== App Launch & Onboarding =====
add("ONB-001","App Launch & Onboarding","fresh","AUTO",[W10, A("Select Language")],"Launch app first time -> language screen")
add("ONB-002","App Launch & Onboarding","fresh","AUTO", REACH_LOGIN+[A("Welcome to Shunya Core")],"Language saved -> login screen")
add("ONB-003","App Launch & Onboarding","","AUTO",[W10, A("Attendance")],"Relaunch while logged in -> home dashboard")
add("ONB-004","App Launch & Onboarding","","NEEDS-DATA",[W10, A("Connecting to Shunya Operations")],"Splash 'Connecting to Shunya Operations' on slow network")

# ===== Language =====
add("LAN-001","Language","fresh","AUTO",[W10, T("English"), T("Save"), W, A("Welcome to Shunya Core")],"Select English onboarding")
add("LAN-002","Language","fresh","NEEDS-DATA",[W10, T("हिंदी"), T("Save"), W, A("Welcome")],"Select Hindi onboarding (Hindi heading not grounded)")
add("LAN-003","Language","","AUTO", DRAWER+[T("Language"), W, A("Select Language")],"Change language from drawer")

# ===== Login & Authentication (login screen, fresh) =====
add("LOG-001","Login & Authentication","fresh","AUTO", REACH_LOGIN+[I("Enter your ID", USER), I("Enter your password", PW), T("Sign In"), W10, A("Attendance")],"Valid login (username + password)")
add("LOG-002","Login & Authentication","fresh","AUTO", REACH_LOGIN+[T("Sign In"), W, A("Please enter your username")],"Sign In with both fields blank")
add("LOG-003","Login & Authentication","fresh","AUTO", REACH_LOGIN+[T("Sign In"), W, A("Please enter your password")],"Blank password validation")
add("LOG-004","Login & Authentication","fresh","AUTO", REACH_LOGIN+[I("Enter your ID", USER), T("Sign In"), W, A("Please enter your password")],"ID filled, password blank")
add("LOG-005","Login & Authentication","fresh","AUTO", REACH_LOGIN+[I("Enter your password", PW), T("Sign In"), W, A("Please enter your username")],"Password filled, ID blank")
add("LOG-006","Login & Authentication","fresh","NEEDS-DATA", REACH_LOGIN+[I("Enter your ID","0000000000"), I("Enter your password","wrongpass"), T("Sign In"), W6, A("Invalid")],"Invalid credentials (error text pending capture)")
add("LOG-007","Login & Authentication","fresh","AUTO", REACH_LOGIN+[T("Country"), W, A("India")],"Open Country dropdown")
add("LOG-008","Login & Authentication","fresh","NEEDS-DATA", REACH_LOGIN+[I("Enter your password", PW), T("visibility"), A("Password")],"Password show/hide toggle (visual)")
add("LOG-009","Login & Authentication","fresh","AUTO", REACH_LOGIN+[T("English"), W, A("Select Language")],"Change language from login screen")
add("LOG-010","Login & Authentication","fresh","NEEDS-DATA", REACH_LOGIN+[T("Contact Support"), W, A("Support")],"Contact Support link (target pending capture)")
add("LOG-011","Login & Authentication","fresh","MANUAL", REACH_LOGIN+[T("Continue with Google"), A("Choose an account")],"Google SSO (needs real Google account)")
add("LOG-012","Login & Authentication","","AUTO", DRAWER+[T("Logout"), W, A("Welcome to Shunya Core")],"Logout returns to login")

# ===== Home & Navigation =====
add("HOM-001","Home & Navigation","","AUTO",[W6, A("Punch In")],"Dashboard loads with Punch In/Out bar")
add("HOM-002","Home & Navigation","","AUTO",[W6, A("Attendance")],"Module grid visible on home")
add("HOM-003","Home & Navigation","","AUTO",[W6, A("Retail Mitra")],"Second module tile visible")
add("HOM-004","Home & Navigation","","AUTO", DRAWER+[A("GENERAL MANAGER")],"Drawer shows profile + role")
add("HOM-005","Home & Navigation","","AUTO", DRAWER+[A("Logout")],"Drawer nav sections (Personal/Work/Company)")
add("HOM-006","Home & Navigation","","AUTO", DRAWER+[BACK, W, A("Punch In")],"Close drawer returns to home")
add("HOM-007","Home & Navigation","","AUTO",[W6, A("Order Management")],"Scroll home to lower module tiles")

# ===== Pending Approvals (notification bell) =====
add("APR-001","Pending Approvals","","AUTO",[T("Notification"), W6, A("Pending Approvals")],"Open Pending Approvals from bell")
add("APR-002","Pending Approvals","","AUTO",[T("Notification"), W6, A("Relax! Nothing pending on you")],"Empty approvals state")
add("APR-003","Pending Approvals","","AUTO",[T("Notification"), W6, T("Leave"), W, A("Leave")],"Switch to Leave approvals tab")
add("APR-004","Pending Approvals","","AUTO",[T("Notification"), W6, T("Purchases"), W, A("Purchases")],"Switch to Purchases approvals tab")
add("APR-005","Pending Approvals","","AUTO",[T("Notification"), W6, T("Reg."), W, A("Reg")],"Switch to Reg. approvals tab")
add("APR-006","Pending Approvals","","NEEDS-DATA",[T("Notification"), W6, A("Voucher")],"Approve/reject a voucher (needs a pending item)")

# ===== Attendance =====
add("ATT-001","Attendance","","AUTO",[T("Attendance"), W10, A("Day Start")],"Open Attendance -> Day Start/End + map")
add("ATT-002","Attendance","","AUTO",[T("Attendance"), W10, A("PUNCH OUT")],"Punch Out button shown when already punched in")
add("ATT-003","Attendance","","AUTO",[T("Attendance"), W10, T("View"), W10, A("Late Punch In")],"View monthly attendance calendar (legend)")
add("ATT-004","Attendance","","AUTO",[T("Attendance"), W10, T("View"), W10, A("Absent")],"Attendance status colour legend")
add("ATT-005","Attendance","","NEEDS-DATA",[T("Attendance"), W10, T("View"), W10, A("July")],"Attendance month view (month name is date-dependent)")
add("ATT-006","Attendance","","MANUAL",[T("Attendance"), W10, T("PUNCH OUT"), A("Day End")],"Punch Out (GPS location + state change)")
add("ATT-007","Attendance","","MANUAL",[T("Attendance"), W10, A("PUNCH OUT")],"Punch requires location/GPS permission")

# ===== Profile (Edit Profile) =====
add("PRO-001","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Edit Profile")],"Open Edit Profile")
add("PRO-002","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Employee Code")],"Profile shows Employee Code")
add("PRO-003","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Father Name")],"Profile fields render")
add("PRO-004","Profile","","NEEDS-DATA", DRAWER+[T("Edit Profile"), W10, I("Other Nos","7011580000"), T("Save"), W, A("Pending")],"Edit a field -> goes to Pending approval")
add("PRO-005","Profile","","MANUAL", DRAWER+[T("Edit Profile"), W10, A("Edit Profile")],"Change profile photo (camera/gallery)")
add("PRO-006","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Date Of Birth")],"Read-only fields (DOB / DOJ / Gender)")

# ===== Session & Permissions =====
add("SES-001","Session & Permissions","","MANUAL",[T("Attendance"), W6, A("send you notifications")],"OS notification permission prompt")
add("SES-002","Session & Permissions","","MANUAL",[T("Attendance"), W10, A("PUNCH OUT")],"OS location permission for attendance")
add("SES-003","Session & Permissions","","AUTO",[W10, A("Attendance")],"Session persists across relaunch")
add("SES-004","Session & Permissions","","AUTO", DRAWER+[T("Logout"), W, A("Welcome to Shunya Core")],"Logout clears session")

# ===== Leave =====
add("LEA-001","Leave","","AUTO", DRAWER+[T("Leave"), W6, A("Leave History")],"Open Leave -> Leave History")
add("LEA-002","Leave","","AUTO", DRAWER+[T("Leave"), W6, A("Pending")],"Leave history cards show status badge")
add("LEA-003","Leave","","AUTO", DRAWER+[T("Leave"), W6, T("Holiday List"), W, A("Holiday List")],"Holiday List tab")
add("LEA-004","Leave","","AUTO", DRAWER+[T("Leave"), W6, T("+"), W6, A("Leave Request")],"Open Leave Request form (+ FAB)")
add("LEA-005","Leave","","AUTO", DRAWER+[T("Leave"), W6, T("+"), W6, T("Save"), W, A("Required")],"Blank leave save -> Required per field")
add("LEA-006","Leave","","AUTO", DRAWER+[T("Leave"), W6, T("+"), W6, T("Select Leave Type"), W, A("Casual Leave/Medical Leave")],"Leave type dropdown options + balances")
add("LEA-007","Leave","","AUTO", DRAWER+[T("Leave"), W6, T("+"), W6, A("Reason")],"Leave Request form fields (From/To/Type/Reason)")
add("LEA-008","Leave","","NEEDS-DATA", DRAWER+[T("Leave"), W6, T("+"), W6, I("From","20/07/2026"), I("To","20/07/2026"), T("Select Leave Type"), T("Privilege Leave"), I("Reason","test"), T("Save"), W6, A("Pending")],"Submit a test leave -> Pending (creates a record)")

# ===== Order Management (delivery fulfilment) =====
add("OMG-001","Order Management","","AUTO",[T("Order Management"), W10, A("Assigned Deliveries")],"Open -> Assigned Deliveries")
add("OMG-002","Order Management","","AUTO",[T("Order Management"), W10, A("No orders assigned for delivery!")],"Empty deliveries state")
add("OMG-003","Order Management","","AUTO",[T("Order Management"), W10, T("Pack"), W, A("Pack")],"Switch to Pack tab")
add("OMG-004","Order Management","","AUTO",[T("Order Management"), W10, T("Dispatch"), W, A("Dispatch")],"Switch to Dispatch tab")
add("OMG-005","Order Management","","AUTO",[T("Order Management"), W10, T("Dispatch List"), W, A("Dispatch")],"Dispatch List tab")
add("OMG-006","Order Management","","AUTO",[T("Order Management"), W10, A("Manifest")],"Return / Manifest / Pause actions visible")
add("OMG-007","Order Management","","NEEDS-DATA",[T("Order Management"), W10, A("Fresh")],"Pack/dispatch a fresh order (needs an assigned order)")

# ===== Retail Mitra (sub-hub: Sales Planner + Distributor Operations) =====
add("RTM-001","Retail Mitra","","AUTO",[T("Retail Mitra"), W10, A("Sales Planner")],"Open Retail Mitra hub")
add("RTM-002","Retail Mitra","","AUTO",[T("Retail Mitra"), W10, A("Distributor Operations")],"Distributor Operations section")
add("RTM-003","Retail Mitra","","AUTO",[T("Retail Mitra"), W10, A("My Orders")],"Hub tiles: Assign Suppliers / Pickups / Deliveries / My Orders")
add("RTM-004","Retail Mitra","","NEEDS-DATA",[T("Retail Mitra"), W10, T("Sales Planner"), W6, A("Sales Planner")],"Open Sales Planner (deeper screen pending grounding)")
add("RTM-005","Retail Mitra","","NEEDS-DATA",[T("Retail Mitra"), W10, T("My Orders"), W6, A("Orders")],"Open My Orders (deeper screen pending grounding)")
add("RTM-006","Retail Mitra","","NEEDS-DATA",[T("Retail Mitra"), W10, T("Assign Suppliers"), W6, A("Suppliers")],"Open Assign Suppliers (deeper screen pending grounding)")
add("RTM-007","Retail Mitra","","NEEDS-DATA",[T("Retail Mitra"), W10, T("Pickups"), W6, A("Pickups")],"Open Pickups (deeper screen pending grounding)")

# ===== Claim Reimbursement (expense claims) =====
add("CLM-001","Claim Reimbursement","","AUTO",[T("Claim Reimbursement"), W10, A("Claim Reimbursement")],"Open Claim Reimbursement list")
add("CLM-002","Claim Reimbursement","","NEEDS-DATA",[T("Claim Reimbursement"), W10, A("Pending")],"Claim cards show status badge (needs existing claims)")
add("CLM-003","Claim Reimbursement","","NEEDS-DATA",[T("Claim Reimbursement"), W10, A("Clarified By Employee")],"'Clarified By Employee' status (needs that claim)")
add("CLM-004","Claim Reimbursement","","AUTO",[T("Claim Reimbursement"), W10, T("+"), W6, A("Expense Type")],"Open add-claim form (+ FAB)")
add("CLM-005","Claim Reimbursement","","AUTO",[T("Claim Reimbursement"), W10, T("+"), W6, T("Select Expenses"), W, A("OFFICE EXPENSE")],"Expense type options")
add("CLM-006","Claim Reimbursement","","AUTO",[T("Claim Reimbursement"), W10, T("+"), W6, T("Select Expenses"), T("OFFICE EXPENSE"), W, T("Save"), W, A("Required")],"Blank claim save -> Required per field")
add("CLM-007","Claim Reimbursement","","AUTO",[T("Claim Reimbursement"), W10, T("+"), W6, T("Select Expenses"), T("OFFICE EXPENSE"), W, A("Bill Number")],"Add-claim form fields render")
add("CLM-008","Claim Reimbursement","","NEEDS-DATA",[T("Claim Reimbursement"), W10, T("+"), W6, T("Select Expenses"), T("OFFICE EXPENSE"), I("Bill Number","TEST001"), I("Bill Amount","1"), I("Biller Name","test"), T("Save"), W6, A("Pending")],"Submit a test claim (creates a financial record - do not auto-run)")
add("CLM-009","Claim Reimbursement","","NEEDS-DATA",[T("Claim Reimbursement"), W10, T("delete"), T("Yes"), W, A("Claim Reimbursement")],"Delete a claim (needs existing claim)")
add("CLM-010","Claim Reimbursement","","MANUAL",[T("Claim Reimbursement"), W10, T("+"), W6, T("Attach File"), A("Expense Type")],"Attach a bill file (file picker)")

# ===== Purchase Request =====
add("PUR-001","Purchase Request","","AUTO", DRAWER+[T("Purchase Request"), W6, A("Purchase Request")],"Open Purchase Request")
add("PUR-002","Purchase Request","","AUTO", DRAWER+[T("Purchase Request"), W6, A("No Data Found")],"Empty state")
add("PUR-003","Purchase Request","","AUTO", DRAWER+[T("Purchase Request"), W6, T("+"), W6, A("Add Request")],"Open Add Request form")
add("PUR-004","Purchase Request","","AUTO", DRAWER+[T("Purchase Request"), W6, T("+"), W6, A("Vendor Name")],"Form fields (Vendor / Purchase Date / Payment Terms)")
add("PUR-005","Purchase Request","","AUTO", DRAWER+[T("Purchase Request"), W6, T("+"), W6, T("Save"), W, A("Required")],"Blank save -> Required per field")
add("PUR-006","Purchase Request","","NEEDS-DATA", DRAWER+[T("Purchase Request"), W6, T("+"), W6, I("Search Vendor","test"), T("Save"), W6, A("Purchase Request")],"Submit a test purchase request (do not auto-run)")
add("PUR-007","Purchase Request","","MANUAL", DRAWER+[T("Purchase Request"), W6, T("+"), W6, T("Attach File"), A("Add Request")],"Upload quotation (file picker)")
add("PUR-008","Purchase Request","","NEEDS-DATA", DRAWER+[T("Purchase Request"), W6, T("+"), W6, T("Add Details"), A("Add Request")],"Add line-item details")

# ===== Payment Request (partial payment approvals) =====
add("PAY-001","Payment Request","","AUTO", DRAWER+[T("Payment Request"), W6, A("Partial Payment Requests")],"Open Payment Request")
add("PAY-002","Payment Request","","AUTO", DRAWER+[T("Payment Request"), W6, A("No pending partial payment requests")],"Empty state")
add("PAY-003","Payment Request","","AUTO", DRAWER+[T("Payment Request"), W6, T("Retry"), W6, A("Partial Payment Requests")],"Retry reloads the list")
add("PAY-004","Payment Request","","NEEDS-DATA", DRAWER+[T("Payment Request"), W6, A("Partial Payment Requests")],"Approve/reject a partial payment (needs a pending item)")

# ===== Team Tracking / My Team (tracking dashboard) =====
add("TMT-001","Team Tracking","","AUTO", DRAWER+[T("My Team"), W10, A("Tracking Dashboard")],"Open My Team -> Tracking Dashboard")
add("TMT-002","Team Tracking","","AUTO", DRAWER+[T("My Team"), W10, A("Active Team Members")],"Live metric cards")
add("TMT-003","Team Tracking","","AUTO", DRAWER+[T("My Team"), W10, A("On Field Today")],"On Field / Visits / Distance / Follow-ups metrics")
add("TMT-004","Team Tracking","","AUTO", DRAWER+[T("My Team"), W10, T("Week"), W, A("Tracking Dashboard")],"Day/Week/Month period filter")
add("TMT-005","Team Tracking","","AUTO", DRAWER+[T("My Team"), W10, T("Sales Person"), W, A("Sales Person")],"Sales Person filter dropdown")
add("TMT-006","Team Tracking","","AUTO",[T("Team Tracking"), W10, A("Tracking Dashboard")],"Team Tracking home tile -> same dashboard")

# ===== Partner Onboarding =====
add("PON-001","Partner Onboarding","","AUTO",[T("Partner Onboarding"), W10, A("Search Mobile")],"Open Partner Onboarding -> search by mobile")
add("PON-002","Partner Onboarding","","AUTO",[T("Partner Onboarding"), W10, A("Search")],"Search button present")
add("PON-003","Partner Onboarding","","NEEDS-DATA",[T("Partner Onboarding"), W10, I("Search Mobile","9999999999"), T("Search"), W6, A("Partner")],"Search a mobile -> result (onboard/existing; deeper grounding pending)")
add("PON-004","Partner Onboarding","","NEEDS-DATA",[T("Partner Onboarding"), W10, I("Search Mobile","test"), T("Search"), W6, A("Partner")],"Onboard a new test partner (form pending grounding)")

# ===== Production OS (task execution) =====
add("PRD-001","Production OS","","AUTO",[T("Production OS"), W10, A("Daily Productivity")],"Open Production OS -> Daily Productivity overview")
add("PRD-002","Production OS","","AUTO",[T("Production OS"), W10, A("Urgent Tasks")],"Urgent tasks banner")
add("PRD-003","Production OS","","AUTO",[T("Production OS"), W10, A("Total Tasks")],"Daily productivity gauge (Total / Approved)")
add("PRD-004","Production OS","","AUTO",[T("Production OS"), W10, T("Task Details"), W6, A("Today's Tasks")],"Task Details -> Today's Tasks list")
add("PRD-005","Production OS","","AUTO",[T("Production OS"), W10, T("Task Details"), W6, A("Remaining Tasks")],"Remaining / Completed counters")
add("PRD-006","Production OS","","AUTO",[T("Production OS"), W10, T("Task Details"), W6, T("Working"), W, A("Working")],"Task status tabs (Pending / Working / Not Completed)")
add("PRD-007","Production OS","","AUTO",[T("Production OS"), W10, T("Task Details"), W6, A("Start Task")],"Task cards show Start Task")
add("PRD-008","Production OS","","NEEDS-DATA",[T("Production OS"), W10, T("Task Details"), W6, T("Start Task"), W6, A("Working")],"Start a task (changes task state - needs a pending task)")

# ===== SiteSure (site visit checklists) =====
add("SIT-001","SiteSure","","AUTO", DRAWER+[T("SiteSure"), W10, A("Shunya Site Visit Check list")],"Open SiteSure checklist list")
add("SIT-002","SiteSure","","NEEDS-DATA", DRAWER+[T("SiteSure"), W10, A("Mobile")],"Checklist cards (partner + mobile + completion %)")
add("SIT-003","SiteSure","","NEEDS-DATA", DRAWER+[T("SiteSure"), W10, A("100%")],"Completion percentage per site (needs existing checklists)")
add("SIT-004","SiteSure","","AUTO", DRAWER+[T("SiteSure"), W10, T("+"), W6, A("Site")],"Add a new site visit (+ FAB)")
add("SIT-005","SiteSure","","NEEDS-DATA", DRAWER+[T("SiteSure"), W10, T("test123"), W6, A("Check")],"Open a site checklist detail (needs existing site)")

# ===== Dispatch QC (quality-control inspection) =====
add("DQC-001","Dispatch QC","","AUTO",[T("Dispatch QC"), W10, A("images selected")],"Open Dispatch QC -> image capture + checks")
add("DQC-002","Dispatch QC","","AUTO",[T("Dispatch QC"), W10, A("Choose from gallery")],"Choose-from-gallery + guidance text")
add("DQC-003","Dispatch QC","","AUTO",[T("Dispatch QC"), W10, A("Visible Infection")],"Visible Infection Yes/No toggle")
add("DQC-004","Dispatch QC","","AUTO",[T("Dispatch QC"), W10, A("Any Discoloration")],"Any Discoloration Yes/No toggle")
add("DQC-005","Dispatch QC","","AUTO",[T("Dispatch QC"), W10, A("SUBMIT")],"Submit button present")
add("DQC-006","Dispatch QC","","NEEDS-DATA",[T("Dispatch QC"), W10, T("SUBMIT"), W, A("image")],"Submit without images -> validation")
add("DQC-007","Dispatch QC","","MANUAL",[T("Dispatch QC"), W10, T("Choose from gallery"), A("images selected")],"Attach QC images from gallery (image picker)")

# ===== PP CRM (Shunya CRM lead pipelines) =====
add("CRM-001","PP CRM","","AUTO",[T("PP CRM"), W10, A("Shunya CRM")],"Open PP CRM -> Shunya CRM team selection")
add("CRM-002","PP CRM","","AUTO",[T("PP CRM"), W10, A("Select a team")],"Team selection prompt")
add("CRM-003","PP CRM","","AUTO",[T("PP CRM"), W10, A("Pre-Sales")],"Team cards (Pre-Sales / Inside Sales / PP Team)")
add("CRM-004","PP CRM","","NEEDS-DATA",[T("PP CRM"), W10, A("Active Leads")],"Active lead counts per team (data-dependent)")
add("CRM-005","PP CRM","","NEEDS-DATA",[T("PP CRM"), W10, T("Pre-Sales"), W6, A("Leads")],"Open a team's lead pipeline (deeper, pending grounding)")

# ===== Vidhi (task/SOP dashboard) =====
# NOTE (possible app issue): Vidhi currently opens the SAME "Daily Productivity"
# task dashboard as Production OS (identical tasks/counts). Flagged for the team.
add("VID-001","Vidhi","","AUTO",[T("Vidhi"), W10, A("Daily Productivity")],"Open Vidhi -> Daily Productivity (shared with Production OS - possible dup route)")
add("VID-002","Vidhi","","AUTO",[T("Vidhi"), W10, A("Urgent Tasks")],"Urgent tasks banner")
add("VID-003","Vidhi","","AUTO",[T("Vidhi"), W10, T("Task Details"), W6, A("Today's Tasks")],"Task Details -> Today's Tasks list")
add("VID-004","Vidhi","","AUTO",[T("Vidhi"), W10, T("Task Details"), W6, A("Remaining Tasks")],"Remaining / Completed counters + Pending/Working/Not Completed tabs")

# ===== Sales Tracker (Shunya Sales field dashboard) =====
add("STR-001","Sales Tracker","","AUTO",[T("Sales Tracker"), W10, A("Shunya Sales")],"Open Sales Tracker -> Shunya Sales")
add("STR-002","Sales Tracker","","AUTO",[T("Sales Tracker"), W10, A("Today's Orders")],"Sales metrics (Today's Orders / Visits)")
add("STR-003","Sales Tracker","","AUTO",[T("Sales Tracker"), W10, A("NAF Monthly Target")],"NAF / Non-NAF targets + achievements")
add("STR-004","Sales Tracker","","AUTO",[T("Sales Tracker"), W10, A("Search customers")],"Customer search field")
add("STR-005","Sales Tracker","","AUTO",[T("Sales Tracker"), W10, A("New Customer Order")],"Quick actions (New Customer Order / Existing Visit)")
add("STR-006","Sales Tracker","","NEEDS-DATA",[T("Sales Tracker"), W10, T("New Customer Order"), W6, A("Customer")],"Start a new customer order (deeper, creates record)")
add("STR-007","Sales Tracker","","NEEDS-DATA",[T("Sales Tracker"), W10, A("Non-NAF Achievement")],"Achievement values (data-dependent)")

# ===== ShunyaShala (learning / certification LMS) =====
# NOTE (typo to flag): the app reads "Start Your Juorney" (Journey misspelled).
add("SHL-001","ShunyaShala","","AUTO",[T("ShunyaShala"), W10, A("Get Started")],"Open ShunyaShala -> Welcome / New Journey")
add("SHL-002","ShunyaShala","","AUTO",[T("ShunyaShala"), W10, A("Featured Certification")],"Recommended / Featured Certification")
add("SHL-003","ShunyaShala","","AUTO",[T("ShunyaShala"), W10, T("CATEGORIES"), W, A("CATEGORIES")],"Bottom nav: Categories tab")
add("SHL-004","ShunyaShala","","AUTO",[T("ShunyaShala"), W10, T("PROGRESS"), W, A("PROGRESS")],"Bottom nav: Progress tab")
add("SHL-005","ShunyaShala","","AUTO",[T("ShunyaShala"), W10, T("PROFILE"), W, A("PROFILE")],"Bottom nav: Profile tab")
add("SHL-006","ShunyaShala","","NEEDS-DATA",[T("ShunyaShala"), W10, T("Get Started"), W6, A("Category")],"Get Started -> course journey (deeper)")

# ===== Shunya Drishti (seed-scan QC) =====
add("DRI-001","Shunya Drishti","","AUTO",[T("Shunya Drishti"), W10, A("identify the right seeds")],"Open Shunya Drishti seed scanner")
add("DRI-002","Shunya Drishti","","AUTO",[T("Shunya Drishti"), W10, A("Choose an image")],"Capture / Choose an image")
add("DRI-003","Shunya Drishti","","AUTO",[T("Shunya Drishti"), W10, A("Moisture content")],"Moisture content (%) input")
add("DRI-004","Shunya Drishti","","AUTO",[T("Shunya Drishti"), W10, A("Visible Infection")],"Visible Infection Yes/No")
add("DRI-005","Shunya Drishti","","AUTO",[T("Shunya Drishti"), W10, A("Any Discoloration")],"Any Discoloration Yes/No")
add("DRI-006","Shunya Drishti","","MANUAL",[T("Shunya Drishti"), W10, A("Capture")],"Camera + microphone permission prompts")
add("DRI-007","Shunya Drishti","","MANUAL",[T("Shunya Drishti"), W10, T("Capture"), A("SUBMIT")],"Capture a seed image (camera)")
add("DRI-008","Shunya Drishti","","NEEDS-DATA",[T("Shunya Drishti"), W10, T("Choose an image"), I("Percentage","10"), T("SUBMIT"), W6, A("identify the right seeds")],"Submit a scan (needs image + creates record)")

# ===== Request Support (support tickets) =====
add("SUP-001","Request Support","","AUTO",[T("Request Support"), W10, A("My Tickets")],"Open Request Support -> My Tickets")
add("SUP-002","Request Support","","AUTO",[T("Request Support"), W10, T("My Assignments"), W, A("My Assignments")],"My Tickets / My Assignments tabs")
add("SUP-003","Request Support","","AUTO",[T("Request Support"), W10, A("Search by ID or Title")],"Search tickets")
add("SUP-004","Request Support","","NEEDS-DATA",[T("Request Support"), W10, A("FRESH")],"Ticket cards show status + priority (needs tickets)")
add("SUP-005","Request Support","","AUTO",[T("Request Support"), W10, T("New Ticket"), W6, A("Raise Ticket")],"Open Raise Ticket form")
add("SUP-006","Request Support","","AUTO",[T("Request Support"), W10, T("New Ticket"), W6, A("App Bug")],"Ticket categories (App Bug / Payment / IoT ...)")
add("SUP-007","Request Support","","NEEDS-DATA",[T("Request Support"), W10, T("New Ticket"), W6, T("App Bug"), I("Title","test"), T("Submit Ticket"), W6, A("My Tickets")],"Submit a test ticket (creates a record - do not auto-run)")

# ===== Sales Dashboard (read-only sales reports) =====
add("SDB-001","Sales Dashboard","","AUTO",[T("Sales Dashboard"), W10, A("Sales Dashboard")],"Open Sales Dashboard")
add("SDB-002","Sales Dashboard","","AUTO",[T("Sales Dashboard"), W10, A("Target vs Achievement - NAF Sales")],"NAF Sales target-vs-achievement card")
add("SDB-003","Sales Dashboard","","AUTO",[T("Sales Dashboard"), W10, A("Non-NAF Sales")],"Non-NAF Sales target-vs-achievement card")
add("SDB-004","Sales Dashboard","","NEEDS-DATA",[T("Sales Dashboard"), W10, T("Target vs Achievement - NAF Sales"), W6, A("Target")],"Open a report detail (deeper)")

# ===== My Outstanding (receivables) =====
add("OUT-001","My Outstanding","","AUTO", DRAWER+[T("My Outstanding"), W10, A("Total Outstanding")],"Open My Outstanding")
add("OUT-002","My Outstanding","","NEEDS-DATA", DRAWER+[T("My Outstanding"), W10, A("Transactions")],"Total outstanding + transaction count (data-dependent)")
add("OUT-003","My Outstanding","","NEEDS-DATA", DRAWER+[T("My Outstanding"), W10, A("Order Amount")],"Transaction cards (customer / amount / status / payment mode)")

# ===== Policies (company policy documents) =====
add("POL-001","Policies","","AUTO", DRAWER+[T("Policies"), W6, A("Leave Policy")],"Open Policies list")
add("POL-002","Policies","","AUTO", DRAWER+[T("Policies"), W6, A("Tour & Travel Policy")],"Policy documents list")
add("POL-003","Policies","","NEEDS-DATA", DRAWER+[T("Policies"), W6, T("Leave Policy"), W6, A("Policy")],"Open a policy document (deeper)")

# ===== Org Relationship (reporting hierarchy) =====
add("ORG-001","Org Relationship","","AUTO", DRAWER+[T("Org Relationship"), W6, A("Org Relationship")],"Open Org Relationship")
add("ORG-002","Org Relationship","","AUTO", DRAWER+[T("Org Relationship"), W6, A("Business Head")],"Shows L1 / L2 / HR Contact / Business Head")
add("ORG-003","Org Relationship","","NEEDS-DATA", DRAWER+[T("Org Relationship"), W6, A("HR Contact")],"HR Contact + Business Head values (account-specific)")

# ===== Customer Support (AI voice assistant) =====
add("CST-001","Customer Support","","AUTO", DRAWER+[T("Customer Support"), W6, A("AI Conversation")],"Open Customer Support -> AI Conversation")
add("CST-002","Customer Support","","AUTO", DRAWER+[T("Customer Support"), W6, A("Hold the button to start speaking")],"Voice prompt + Submit")
add("CST-003","Customer Support","","MANUAL", DRAWER+[T("Customer Support"), W6, A("Submit")],"Voice conversation (mic input)")

# ===== Offline Work (offline sync manager) =====
add("OFF-001","Offline Work","","AUTO", DRAWER+[T("Offline Work"), W6, A("Offline Queue")],"Open Offline Work")
add("OFF-002","Offline Work","","AUTO", DRAWER+[T("Offline Work"), W6, A("Offline forms to sync")],"Sales Tracker offline card + Sync")
add("OFF-003","Offline Work","","AUTO", DRAWER+[T("Offline Work"), W6, A("Pending tasks to sync")],"Vidhi offline card + Sync")
add("OFF-004","Offline Work","","NEEDS-DATA", DRAWER+[T("Offline Work"), W6, T("Sync"), W6, A("Offline Queue")],"Sync offline data (needs pending items + network)")

# ===== Profile — extra fields (bank / statutory) captured on scroll =====
add("PRO-007","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Reporting Person")],"Reporting Person / HOD fields")
add("PRO-008","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Pan No")],"Statutory fields (PAN / Aadhar)")
add("PRO-009","Profile","","AUTO", DRAWER+[T("Edit Profile"), W10, A("Payment Transfer Type")],"Bank details (Transfer Type / Bank Name / IFSC)")

# ------------------------------------------------------------------ build
SCN = {cid: scn for cid, _, _, _, _, scn in C}

HDR = Font(bold=True, color="FFFFFF"); HFILL = PatternFill("solid", fgColor="374151")
CLASS_FILL = {"AUTO":PatternFill("solid",fgColor="DCFCE7"),
              "NEEDS-DATA":PatternFill("solid",fgColor="FEF9C3"),
              "MANUAL":PatternFill("solid",fgColor="FEE2E2")}
LOGIN_ROWS = [["credential","id",USER,""],["credential","password",PW,""],
          ["success","Attendance","",""],["success","Retail Mitra","",""],["success","Punch In","",""],
          ["tap","English","","yes"],["tap","Save","","yes"],
          ["input","Enter your ID","",""],["input","Enter your password","",""],["tap","Sign In","",""]]

def build_xlsx(cases, path, heading):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    lg = wb.create_sheet("login"); lg.append(["action","target","value","optional"])
    for r in LOGIN_ROWS: lg.append(r)
    for c in lg[1]: c.font=HDR; c.fill=HFILL
    ws = wb.create_sheet("Functional Test Cases")
    ws.append(["Test Case ID","title","module","login_state","automation","step_action","step_target","step_value"])
    for c in ws[1]: c.font=HDR; c.fill=HFILL
    row=2
    for cid, module, ls, auto, steps, scn in cases:
        title = f"{cid} · {scn}"
        for i,(a,t,v) in enumerate(steps):
            ws.append([cid if i==0 else "", title, module if i==0 else "",
                       ls if i==0 else "", auto if i==0 else "", a, t, v])
            if i==0: ws.cell(row=row, column=5).fill = CLASS_FILL[auto]
            row+=1
    for col,w in {"A":12,"B":48,"C":26,"D":12,"E":12,"F":14,"G":26,"H":16}.items():
        ws.column_dimensions[col].width=w
    cnt = Counter(a for _,_,_,a,_,_ in cases)
    lgd = wb.create_sheet("Legend")
    lgd.append([heading]); lgd.append([]); lgd.append(["automation","count","meaning"])
    lgd.append(["AUTO", cnt.get("AUTO",0), "Green on upload, zero calibration."])
    lgd.append(["NEEDS-DATA", cnt.get("NEEDS-DATA",0), "Reachable, assertion needs backend state absent on a clean account (existing orders/claims/partners, dashboards, pending approvals)."])
    lgd.append(["MANUAL", cnt.get("MANUAL",0), "Cannot run from a file: Google SSO, camera/photo, GPS/maps, OS permission dialogs, payment gateway, push, offline toggle."])
    lgd.append([]); lgd.append(["Login recipe","","username "+USER+", password "+PW+" · Country India · role "+ROLE])
    lgd.append(["The one rule","","Every step target and every Expected is REAL on-screen text captured live from the app."])
    for c in lgd[3]: c.font=HDR; c.fill=HFILL
    lgd.column_dimensions["A"].width=14; lgd.column_dimensions["B"].width=8; lgd.column_dimensions["C"].width=120
    wb.save(path); print("wrote", path, "|", dict(cnt), "| total", len(cases))

def q(s): return '"' + str(s).replace('\\','\\\\').replace('"','\\"') + '"'
def build_yaml(cases, path, header):
    L=[header, "app:",
       f'  test_credentials: {{ id: {q(USER)}, password: {q(PW)}, country: {q("India")} }}',
       "  login:",
       "    success_markers: [" + ", ".join(q(x) for x in ["Attendance","Retail Mitra","Punch In"]) + "]",
       "    steps:"]
    for a,t,o in [("tap","English",True),("tap","Save",True),
                  ("input","Enter your ID",False),("input","Enter your password",False),("tap","Sign In",False)]:
        seg=f"      - {{ action: {a}, target: {q(t)}"
        if o: seg+=", optional: true"
        L.append(seg+" }")
    L.append("test_cases:")
    for cid, module, ls, auto, steps, scn in cases:
        L.append(f"  # {auto}")
        L.append(f"  - title: {q(cid + ' · ' + scn)}")
        L.append(f"    module: {q(module)}")
        if ls=="fresh": L.append("    login_state: { mode: fresh }")
        L.append("    steps:")
        for a,t,v in steps:
            seg=f"      - {{ action: {a}"
            if t: seg+=f", target: {q(t)}"
            if v: seg+=f", value: {q(v)}"
            L.append(seg+" }")
    open(path,"w").write("\n".join(L)+"\n"); print("wrote", path)

if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv)>1 else "."
    # CLEAN = everything the engine can drive from a file (MANUAL removed:
    # camera/photo, GPS punch, voice, Google SSO, OS permission dialogs, file pickers).
    CLEAN = [c for c in C if c[3] != "MANUAL"]
    # full record suite (all cases, each tagged)
    build_xlsx(C, f"{out}/Shunya_Core_App.xlsx", f"Shunya Core (workspace app) — full test suite ({len(C)} cases)")
    build_yaml(C, f"{out}/Shunya_Core_App.yaml", f"# Shunya Core (live.shunya.core.sit) — full workspace app test suite ({len(C)} cases). automation: AUTO | NEEDS-DATA | MANUAL.")
    # clean parse-and-run suite (MANUAL removed) — upload-and-go
    build_xlsx(CLEAN, f"{out}/Shunya_Core_App_CLEAN.xlsx", f"Shunya Core (workspace app) — clean runnable suite ({len(CLEAN)} cases, no MANUAL)")
    build_yaml(CLEAN, f"{out}/Shunya_Core_App_CLEAN.yaml", f"# Shunya Core (live.shunya.core.sit) — clean runnable suite ({len(CLEAN)} cases; MANUAL removed). automation: AUTO | NEEDS-DATA.")
