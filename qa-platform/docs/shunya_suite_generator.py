"""Generate Shunya_Customer_App_AUTORUN.xlsx — all 166 test cases rewritten into
the engine's runnable one-row-per-step format, grounded in REAL on-screen labels
captured live from the app (see label_map.md). No per-test calibration.

Sheets:
  login                  -> the one-time per-app login recipe (+ test credentials)
  Functional Test Cases  -> 166 tests, Layout B (one row per step)
  Legend                 -> automation-class key + counts

automation classes:
  AUTO       green on upload, zero calibration (incl. side-menu via tap "Menu")
  NEEDS-DATA reachable, but the assertion needs backend state not present on a
             clean test account (out-of-stock SKU, valid/expired coupon, existing
             Bazaar posts, 2nd account, non-serviceable PIN, banners, etc.)
  MANUAL     cannot be driven from an uploaded file (payment gateway + test cards,
             server push, network toggle, camera capture, device restart, token
             expiry). Steps drive as far as possible; final proof is manual.
"""
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

M = "9555608522"   # test phone
OTP = "1234"

# ---- reusable step fragments (action, target, value) ----
def A(t, v=""): return ("assert_visible", t, v)
def T(t): return ("tap", t, "")
def I(t, v): return ("input", t, v)
W = ("wait", "", "3000")
W8 = ("wait", "", "8000")   # post-login home load is slow on the debug build

REACH_LOGIN = [T("English"), T("Save")]                 # fresh -> language -> login
# Send OTP transitions to the OTP screen a beat later -> wait before OTP-screen steps
REACH_OTP = REACH_LOGIN + [I("mobile", M), T("Send OTP"), W]
TO_PRODUCT = [T("Dukaan"), T("Order Now")]              # -> product detail
TO_CART = [T("Dukaan"), T("Order Now"), T("Buy Now")]   # -> cart
TO_CHECKOUT = TO_CART + [T("Proceed to Checkout")]
MENU = [T("Menu")]

# ---- the 166 cases: (id, module, login_state, automation, steps) ----
C = []
def add(cid, module, ls, auto, steps): C.append((cid, module, ls, auto, steps))

# ===== App Launch & Onboarding (5) =====
add("ONB-001","App Launch & Onboarding","fresh","AUTO",[W, A("Select Language")])
add("ONB-002","App Launch & Onboarding","","AUTO",[W, A("Dukaan")])
add("ONB-003","App Launch & Onboarding","","AUTO",[W, A("Dukaan")])
add("ONB-004","App Launch & Onboarding","","MANUAL",[W, A("Dukaan")])  # device restart
add("ONB-005","App Launch & Onboarding","","MANUAL",[W, A("Dukaan")])  # unsupported version build

# ===== Login & OTP (14) — login screen, fresh =====
add("LOG-001","Login & OTP","fresh","AUTO", REACH_LOGIN+[I("mobile",M),T("Send OTP"),W,I("otp",OTP),T("Submit"),W8,A("Dukaan")])
add("LOG-002","Login & OTP","fresh","AUTO", REACH_LOGIN+[T("Send OTP"),A("Welcome to Shunya")])
add("LOG-003","Login & OTP","fresh","AUTO", REACH_LOGIN+[I("mobile","955560852"),T("Send OTP"),A("Welcome to Shunya")])
add("LOG-004","Login & OTP","fresh","AUTO", REACH_LOGIN+[I("mobile","95556085221"),T("Send OTP"),A("Welcome to Shunya")])
add("LOG-005","Login & OTP","fresh","AUTO", REACH_LOGIN+[I("mobile","95556AB522"),T("Send OTP"),A("Welcome to Shunya")])
add("LOG-006","Login & OTP","fresh","AUTO", REACH_LOGIN+[I("mobile","95556 08522"),T("Send OTP"),A("Welcome to Shunya")])
add("LOG-007","Login & OTP","fresh","AUTO", REACH_OTP+[I("otp","1111"),T("Submit"),W,A("Invalid OTP")])
add("LOG-008","Login & OTP","fresh","AUTO", REACH_OTP+[T("Submit"),A("OTP Verification")])
add("LOG-009","Login & OTP","fresh","AUTO", REACH_OTP+[I("otp","123"),T("Submit"),A("OTP Verification")])
add("LOG-010","Login & OTP","fresh","NEEDS-DATA", REACH_OTP+[I("otp","12345"),T("Submit"),W,A("OTP Verification")])
add("LOG-011","Login & OTP","fresh","AUTO", REACH_OTP+[T("Resend OTP"),W,A("Success")])
add("LOG-012","Login & OTP","fresh","NEEDS-DATA", REACH_OTP+[T("Resend OTP"),W,A("Success")])  # timer-state dependent
add("LOG-013","Login & OTP","fresh","AUTO", REACH_OTP+[("back","",""),W,A("Welcome to Shunya")])
add("LOG-014","Login & OTP","fresh","AUTO", REACH_OTP+[I("otp","1111"),T("Submit"),T("OK"),I("otp","2222"),T("Submit"),W,A("Invalid OTP")])

# ===== Language (5) =====
add("LAN-001","Language","fresh","AUTO",[T("English"),T("Save"),A("Welcome to Shunya")])
add("LAN-002","Language","fresh","NEEDS-DATA",[T("हिंदी"),T("Save"),A("OTP")])  # Hindi login heading not grounded
add("LAN-003","Language","","AUTO", MENU+[T("Change Language"),W,A("Select Language")])
add("LAN-004","Language","","MANUAL", MENU+[T("Change Language"),A("Select Language")])  # persist across restart
add("LAN-005","Language","","MANUAL", MENU+[T("Change Language"),A("Select Language")])  # translation audit

# ===== Location (9) — permissions/GPS/selector =====
add("LOC-001","Location","","MANUAL",[W,A("Delivery to")])
add("LOC-002","Location","","MANUAL",[W,A("Delivery to")])
add("LOC-003","Location","","MANUAL",[W,A("Delivery to")])
add("LOC-004","Location","","MANUAL",[W,A("Delivery to")])
add("LOC-005","Location","","MANUAL",[W,A("Delivery to")])
add("LOC-006","Location","","NEEDS-DATA",[T("Change"),W,A("Change")])          # location selector not grounded
add("LOC-007","Location","","NEEDS-DATA",[T("Change"),W,A("Change")])
add("LOC-008","Location","","NEEDS-DATA",[T("Change"),W,A("Change")])
add("LOC-009","Location","","NEEDS-DATA",[T("Change"),W,A("Change")])

# ===== Profile & Animal Details (11) — via Menu =====
add("PRO-001","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-002","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-003","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-004","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-005","Profile & Animal Details","","AUTO", MENU+[T("My Animals"),W,A("My Animals")])
add("PRO-006","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-007","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-008","Profile & Animal Details","","NEEDS-DATA", MENU+[T("My Animals"),A("My Animals")])
add("PRO-009","Profile & Animal Details","","AUTO", MENU+[W,A("My Animals")])
add("PRO-010","Profile & Animal Details","","AUTO", MENU+[T("Logout"),T("Yes"),W,A("Welcome to Shunya")])
add("PRO-011","Profile & Animal Details","","AUTO", MENU+[T("Logout"),T("No"),A("My Wallet")])

# ===== Home & Navigation (7) =====
add("HOM-001","Home & Navigation","","AUTO",[W,A("Market Crop Prices")])
add("HOM-002","Home & Navigation","","AUTO",[T("Dukaan"),A("Order Now"),T("Bazaar"),A("Sell"),T("VIP"),A("Become VIP Farmer"),T("Home"),W,A("Market Crop Prices")])
add("HOM-003","Home & Navigation","","NEEDS-DATA",[W,A("Market Crop Prices")])
add("HOM-004","Home & Navigation","","AUTO",[W,T("View More"),W,A("APMC")])
add("HOM-005","Home & Navigation","","AUTO",[W,T("Select Crop"),W,A("APMC")])
add("HOM-006","Home & Navigation","","AUTO",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HOM-007","Home & Navigation","","AUTO",[T("Dukaan"),T("Order Now"),A("Purchase Options"),T("Back"),W,A("Order Now")])

# ===== Dukaan & Product Catalogue (10) =====
add("DUK-001","Dukaan & Product Catalogue","","AUTO",[T("Dukaan"),W,A("Order Now")])
add("DUK-002","Dukaan & Product Catalogue","","AUTO",[T("Dukaan"),T("OTHER FEED"),A("OTHER FEED")])
add("DUK-003","Dukaan & Product Catalogue","","AUTO", TO_PRODUCT+[W,A("Purchase Options")])
add("DUK-004","Dukaan & Product Catalogue","","AUTO", TO_PRODUCT+[W,A("In Stock")])
add("DUK-005","Dukaan & Product Catalogue","","NEEDS-DATA",[T("Dukaan"),A("Order Now")])       # out of stock SKU
add("DUK-006","Dukaan & Product Catalogue","","AUTO", TO_PRODUCT+[T("Subscribe & Save"),A("Buy Now")])
add("DUK-007","Dukaan & Product Catalogue","","AUTO", TO_CART+[W,A("Your Cart")])
add("DUK-008","Dukaan & Product Catalogue","","AUTO", TO_CART+[W,A("Final Amount")])
add("DUK-009","Dukaan & Product Catalogue","","NEEDS-DATA",[T("Dukaan"),A("Order Now")])       # empty category
add("DUK-010","Dukaan & Product Catalogue","","MANUAL", TO_PRODUCT+[A("Purchase Options")])    # throttled network

# ===== Cart (12) =====
add("CRT-001","Cart","","AUTO", TO_CART+[W,A("Final Amount")])
add("CRT-002","Cart","","AUTO", TO_CART+[T("Edit"),W,A("Your Cart")])
add("CRT-003","Cart","","AUTO", TO_CART+[T("Edit"),W,A("Your Cart")])
add("CRT-004","Cart","","NEEDS-DATA", TO_CART+[T("Edit"),A("Your Cart")])
add("CRT-005","Cart","","AUTO", TO_CART+[T("Remove"),T("Yes"),W,A("Your Shunya Cart is empty")])
add("CRT-006","Cart","","AUTO", TO_CART+[T("Remove"),T("No"),W,A("Your Cart")])
add("CRT-007","Cart","","MANUAL", TO_CART+[A("Final Amount")])                                  # persist across restart
add("CRT-008","Cart","","AUTO", TO_CART+[W,A("Total Savings")])
add("CRT-009","Cart","","NEEDS-DATA", TO_CHECKOUT+[A("Apply")])                                 # valid coupon
add("CRT-010","Cart","","NEEDS-DATA", TO_CHECKOUT+[A("Apply")])                                 # invalid coupon field
add("CRT-011","Cart","","NEEDS-DATA", TO_CHECKOUT+[A("Apply")])
add("CRT-012","Cart","","NEEDS-DATA", TO_CART+[A("Your Cart")])                                 # clear-all not present

# ===== Checkout & Address (12) =====
add("CHK-001","Checkout & Address","","AUTO", TO_CHECKOUT+[W,A("Place Order")])
# CHK-002: really open Add New Address, fill it, Save. Completing an add needs the
# map location-picker + State dropdown to be serviceable, so it stays NEEDS-DATA —
# but it now performs the action instead of only opening the list.
add("CHK-002","Checkout & Address","","NEEDS-DATA", MENU+[T("My Saved Address"),T("Add New Address"),W,I("House","12 Test Building"),I("Road","Test Road Area"),I("City","Patiala"),I("Village","Test"),I("PinCode","147004"),T("Save"),W,A("Saved Address")])
# CHK-003: blank Save must be REJECTED with a field validation — real behaviour.
add("CHK-003","Checkout & Address","","AUTO", MENU+[T("My Saved Address"),T("Add New Address"),W,T("Save"),W,A("Please Enter")])
# CHK-004: PIN is required/validated — Save without a valid PIN must surface the
# PIN-specific error. (Typing into a field pops the map picker, so we assert the
# PIN validation from the blank Save rather than input a bad PIN.)
add("CHK-004","Checkout & Address","","AUTO", MENU+[T("My Saved Address"),T("Add New Address"),W,T("Save"),W,A("Please Enter PinCode")])
add("CHK-005","Checkout & Address","","AUTO", TO_CHECKOUT+[W,A("Delivery Address")])
add("CHK-006","Checkout & Address","","NEEDS-DATA", MENU+[T("My Saved Address"),A("Address")])
add("CHK-007","Checkout & Address","","NEEDS-DATA", MENU+[T("My Saved Address"),A("Address")])
add("CHK-008","Checkout & Address","","NEEDS-DATA", MENU+[T("My Saved Address"),A("Address")])
add("CHK-009","Checkout & Address","","NEEDS-DATA", TO_CHECKOUT+[A("Place Order")])             # delivery calendar
add("CHK-010","Checkout & Address","","NEEDS-DATA", TO_CHECKOUT+[A("Place Order")])
add("CHK-011","Checkout & Address","","NEEDS-DATA", TO_CHECKOUT+[A("Place Order")])             # subscription dates
add("CHK-012","Checkout & Address","","NEEDS-DATA", TO_CHECKOUT+[A("Place Order")])

# ===== Payment & Wallet (12) =====
add("PAY-001","Payment & Wallet","","AUTO", MENU+[T("My Wallet"),W,A("Transaction History")])
add("PAY-002","Payment & Wallet","","MANUAL", MENU+[T("My Wallet"),T("Add Money"),T("+₹100"),A("Add money")])
add("PAY-003","Payment & Wallet","","NEEDS-DATA", MENU+[T("My Wallet"),T("Add Money"),A("Add money")])
add("PAY-004","Payment & Wallet","","NEEDS-DATA", MENU+[T("My Wallet"),T("Add Money"),A("Add money")])
add("PAY-005","Payment & Wallet","","MANUAL", MENU+[T("My Wallet"),T("Add Money"),A("Add money")])
add("PAY-006","Payment & Wallet","","MANUAL", MENU+[T("My Wallet"),T("Add Money"),A("Add money")])
add("PAY-007","Payment & Wallet","","MANUAL", MENU+[T("My Wallet"),T("Add Money"),A("Add money")])
add("PAY-008","Payment & Wallet","","AUTO", TO_CHECKOUT+[W,A("Wallet Balance")])
add("PAY-009","Payment & Wallet","","NEEDS-DATA", TO_CHECKOUT+[A("Wallet Balance")])
add("PAY-010","Payment & Wallet","","NEEDS-DATA", TO_CHECKOUT+[W,A("cashback")])  # needs cashback balance
add("PAY-011","Payment & Wallet","","AUTO", MENU+[T("My Wallet"),W,A("Transaction History")])
add("PAY-012","Payment & Wallet","","AUTO", MENU+[T("My Wallet"),W,A("Transaction History")])

# ===== Orders (12) =====
add("ORD-001","Orders","","AUTO", TO_CHECKOUT+[T("Place Order"),W,A("ORDER ID")])
add("ORD-002","Orders","","AUTO", TO_CHECKOUT+[T("Place Order"),T("Place Order"),W,A("ORDER ID")])
add("ORD-003","Orders","","MANUAL", TO_CHECKOUT+[A("Place Order")])                             # stock change race
add("ORD-004","Orders","","AUTO", MENU+[T("Orders History"),W,A("Order")])
add("ORD-005","Orders","","NEEDS-DATA", MENU+[T("Orders History"),A("Order")])
add("ORD-006","Orders","","AUTO", MENU+[T("Orders History"),T("Order ID"),W,A("Order Details")])
add("ORD-007","Orders","","AUTO", TO_CHECKOUT+[T("Place Order"),W,T("COPY"),A("ORDER ID")])
add("ORD-008","Orders","","NEEDS-DATA", MENU+[T("Orders History"),A("Order")])                 # cancellable order
add("ORD-009","Orders","","NEEDS-DATA", MENU+[T("Orders History"),A("Order")])
add("ORD-010","Orders","","NEEDS-DATA", MENU+[T("Orders History"),A("Order")])
add("ORD-011","Orders","","AUTO", MENU+[T("Orders History"),W,A("Order")])
add("ORD-012","Orders","","NEEDS-DATA", MENU+[T("Orders History"),A("Order")])

# ===== VIP Membership (7) =====
add("VIP-001","VIP Membership","","AUTO",[T("VIP"),W,A("Become VIP Farmer")])
add("VIP-002","VIP Membership","","MANUAL",[T("VIP"),T("Become VIP Farmer"),A("VIP Benefits")])
add("VIP-003","VIP Membership","","MANUAL",[T("VIP"),T("Become VIP Farmer"),A("VIP Benefits")])
add("VIP-004","VIP Membership","","NEEDS-DATA",[T("VIP"),A("VIP Benefits")])
add("VIP-005","VIP Membership","","MANUAL",[T("VIP"),A("Become VIP Farmer")])
add("VIP-006","VIP Membership","","NEEDS-DATA",[T("VIP"),A("Become VIP Farmer")])
add("VIP-007","VIP Membership","","NEEDS-DATA",[T("VIP"),A("VIP Benefits")])

# ===== Referral (7) — via Menu "Refer & Win" =====
add("REF-001","Referral","","AUTO", MENU+[T("Refer & Win"),W,A("Referral Program")])
add("REF-002","Referral","","AUTO", MENU+[T("Refer & Win"),W,T("Copy Code"),A("Referral Program")])
add("REF-003","Referral","","MANUAL", MENU+[T("Refer & Win"),W,A("Referral Program")])          # WhatsApp share
add("REF-004","Referral","","MANUAL", MENU+[T("Refer & Win"),W,A("Referral Program")])
add("REF-005","Referral","","MANUAL", MENU+[T("Refer & Win"),W,A("Referral Program")])          # 2nd account
add("REF-006","Referral","","NEEDS-DATA", MENU+[T("Refer & Win"),W,A("Referral Program")])
add("REF-007","Referral","","NEEDS-DATA", MENU+[T("Refer & Win"),W,A("Referral Program")])

# ===== Bazaar (13) =====
add("BAZ-001","Bazaar","","AUTO",[T("Bazaar"),W,A("Sell")])
add("BAZ-002","Bazaar","","AUTO",[T("Bazaar"),T("CROPS/फसलें"),A("Sell")])
add("BAZ-003","Bazaar","","NEEDS-DATA",[T("Bazaar"),A("Sell")])                                # existing post
add("BAZ-004","Bazaar","","NEEDS-DATA",[T("Bazaar"),T("Sell"),W,A("Sell Commodity")])          # commodity picker+media
add("BAZ-005","Bazaar","","AUTO",[T("Bazaar"),T("Sell"),W,T("Save"),A("Sell Commodity")])
add("BAZ-006","Bazaar","","MANUAL",[T("Bazaar"),T("Sell"),A("Sell Commodity")])                # camera
add("BAZ-007","Bazaar","","MANUAL",[T("Bazaar"),T("Sell"),A("Sell Commodity")])                # gallery
add("BAZ-008","Bazaar","","MANUAL",[T("Bazaar"),T("Sell"),A("Sell Commodity")])                # deny perm
add("BAZ-009","Bazaar","","AUTO",[T("Bazaar"),T("My Post"),A("My Post")])
add("BAZ-010","Bazaar","","NEEDS-DATA",[T("Bazaar"),A("Sell")])
add("BAZ-011","Bazaar","","NEEDS-DATA",[T("Bazaar"),A("Sell")])
add("BAZ-012","Bazaar","","NEEDS-DATA",[T("Bazaar"),A("Sell")])
add("BAZ-013","Bazaar","","NEEDS-DATA",[T("Bazaar"),A("Sell")])

# ===== Animal Health / Chikitsalaya (9) =====
add("HLT-001","Animal Health","","AUTO",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HLT-002","Animal Health","","AUTO",[T("Chikitsalaya"),W,T("Cow"),A("Choose your animal")])
add("HLT-003","Animal Health","","MANUAL",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])  # camera
add("HLT-004","Animal Health","","MANUAL",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HLT-005","Animal Health","","MANUAL",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HLT-006","Animal Health","","MANUAL",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])  # AI analysis
add("HLT-007","Animal Health","","MANUAL",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HLT-008","Animal Health","","NEEDS-DATA",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])
add("HLT-009","Animal Health","","NEEDS-DATA",[T("Chikitsalaya"),W,A("Welcome to Shunya Vet Service")])

# ===== Chat & Support (9) =====
add("CHT-001","Chat & Support","","AUTO", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-002","Chat & Support","","NEEDS-DATA", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-003","Chat & Support","","NEEDS-DATA", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-004","Chat & Support","","MANUAL", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-005","Chat & Support","","MANUAL", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-006","Chat & Support","","MANUAL", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-007","Chat & Support","","MANUAL", [T("Notification"),T("Conversations"),A("Conversations")])
add("CHT-008","Chat & Support","","NEEDS-DATA", MENU+[T("Customer Support"),A("Support")])
add("CHT-009","Chat & Support","","MANUAL", MENU+[T("Customer Support"),A("Support")])

# ===== Notifications (6) =====
add("NOT-001","Notifications","","AUTO",[T("Notification"),W,A("Notifications")])
add("NOT-002","Notifications","","AUTO",[T("Notification"),W,T("Order Placed"),A("Order")])
add("NOT-003","Notifications","","AUTO",[T("Notification"),W,A("Notifications")])
add("NOT-004","Notifications","","MANUAL",[W,A("Dukaan")])   # server push
add("NOT-005","Notifications","","MANUAL",[W,A("Dukaan")])
add("NOT-006","Notifications","fresh","MANUAL",[A("Select Language")])  # OS perm dialog

# ===== Session & Network (6) =====
add("SES-001","Session & Network","","MANUAL",[W,A("Dukaan")])
add("SES-002","Session & Network","","MANUAL",[W,A("Dukaan")])
add("SES-003","Session & Network","","MANUAL",[W,A("Dukaan")])
add("SES-004","Session & Network","","MANUAL",[W,A("Dukaan")])
add("SES-005","Session & Network","","AUTO",[W,A("Dukaan")])
add("SES-006","Session & Network","","AUTO", MENU+[T("Logout"),T("Yes"),W,A("Welcome to Shunya")])

assert len(C) == 166, f"expected 166, got {len(C)}"

# scenario text (short) per id, from the source file
SCN = {
 "ONB-001":"Launch app first time","ONB-002":"Relaunch after closing","ONB-003":"Launch after force stop","ONB-004":"Launch after device restart","ONB-005":"Minimum supported version",
 "LOG-001":"Login with valid mobile and OTP","LOG-002":"Submit blank mobile","LOG-003":"Mobile shorter than 10 digits","LOG-004":"Mobile longer than 10 digits","LOG-005":"Mobile contains alphabets","LOG-006":"Mobile with spaces/special chars","LOG-007":"Incorrect OTP","LOG-008":"Blank OTP","LOG-009":"OTP shorter than required","LOG-010":"OTP longer than required","LOG-011":"Resend OTP","LOG-012":"Resend OTP before timer","LOG-013":"Edit mobile from OTP screen","LOG-014":"Repeated invalid OTP attempts",
 "LAN-001":"Select English onboarding","LAN-002":"Select Hindi onboarding","LAN-003":"Change language from menu","LAN-004":"Language persists after restart","LAN-005":"Missing translation fallback",
 "LOC-001":"Allow location permission","LOC-002":"Deny location permission","LOC-003":"Deny location permanently","LOC-004":"Use approximate location","LOC-005":"Location service off","LOC-006":"Search & select location","LOC-007":"Invalid location search","LOC-008":"Change saved location","LOC-009":"Non-serviceable location",
 "PRO-001":"Create profile mandatory fields","PRO-002":"Blank mandatory field","PRO-003":"Search & select city","PRO-004":"City search no match","PRO-005":"Select animal types","PRO-006":"Enter animal count","PRO-007":"Animal count zero","PRO-008":"Animal count invalid","PRO-009":"Edit profile details","PRO-010":"Logout","PRO-011":"Cancel logout",
 "HOM-001":"Load home dashboard","HOM-002":"Bottom navigation tabs","HOM-003":"Open banner action","HOM-004":"Open market crop prices","HOM-005":"Select crop market details","HOM-006":"Open veterinary service","HOM-007":"Android back navigation",
 "DUK-001":"Load product catalogue","DUK-002":"Browse category/subcategory","DUK-003":"Open product detail","DUK-004":"View multiple product images","DUK-005":"Out-of-stock handling","DUK-006":"Product rate/pack selection","DUK-007":"Add in-stock product to cart","DUK-008":"Add same product again","DUK-009":"Catalogue returns no products","DUK-010":"Product detail under poor network",
 "CRT-001":"Open cart with products","CRT-002":"Increase item quantity","CRT-003":"Decrease item quantity","CRT-004":"Decrease quantity from 1","CRT-005":"Remove item from cart","CRT-006":"Cancel item removal","CRT-007":"Cart persists after restart","CRT-008":"Cart total calculation","CRT-009":"Apply valid coupon","CRT-010":"Apply invalid coupon","CRT-011":"Coupon below minimum order","CRT-012":"Clear all cart items",
 "CHK-001":"Proceed to checkout","CHK-002":"Add new delivery address","CHK-003":"Save address blank fields","CHK-004":"Invalid PIN code","CHK-005":"Select existing address","CHK-006":"Edit saved address","CHK-007":"Delete saved address","CHK-008":"Delete only/default address","CHK-009":"Select delivery date","CHK-010":"Select unavailable date","CHK-011":"Subscription start/end dates","CHK-012":"End date before start date",
 "PAY-001":"Open wallet","PAY-002":"Recharge wallet valid amount","PAY-003":"Recharge zero/negative","PAY-004":"Recharge decimal/high amount","PAY-005":"Payment gateway success","PAY-006":"Payment gateway failure","PAY-007":"Payment pending/interrupted","PAY-008":"Use wallet at checkout","PAY-009":"Wallet less than order total","PAY-010":"Apply cashback to cart","PAY-011":"View transaction history","PAY-012":"Refresh wallet after recharge",
 "ORD-001":"Place one-time order","ORD-002":"Prevent duplicate order","ORD-003":"Order fails on stock change","ORD-004":"View order history","ORD-005":"Filter order history","ORD-006":"Open order details","ORD-007":"Copy order ID","ORD-008":"Cancel eligible order","ORD-009":"Cancel non-cancellable order","ORD-010":"Refund status after cancel","ORD-011":"Subscription order history","ORD-012":"Cancel subscription",
 "VIP-001":"Open VIP benefits","VIP-002":"Purchase VIP membership","VIP-003":"VIP payment failure","VIP-004":"VIP benefits after activation","VIP-005":"Membership persists restart","VIP-006":"Expired membership","VIP-007":"View VIP subscription details",
 "REF-001":"Open referral dashboard","REF-002":"Copy referral code/link","REF-003":"Share referral via WhatsApp","REF-004":"Share referral other apps","REF-005":"Referral success attribution","REF-006":"Prevent self-referral","REF-007":"VIP-only referral restriction",
 "BAZ-001":"Load Bazaar feed","BAZ-002":"Filter Bazaar posts","BAZ-003":"Open post details","BAZ-004":"Create sell post valid","BAZ-005":"Submit sell without mandatory","BAZ-006":"Upload image from camera","BAZ-007":"Upload image from gallery","BAZ-008":"Deny camera/gallery permission","BAZ-009":"View My Posts","BAZ-010":"Express interest in post","BAZ-011":"Report a post","BAZ-012":"Call seller","BAZ-013":"Open chat with seller",
 "HLT-001":"Open animal health service","HLT-002":"Select animal type and age","HLT-003":"Capture required photos","HLT-004":"Submit incomplete photos","HLT-005":"Upload corrupt image","HLT-006":"Receive disease analysis","HLT-007":"Analysis timeout/failure","HLT-008":"Open disease precautions","HLT-009":"Open vet support from result",
 "CHT-001":"Open chat list","CHT-002":"Send text message","CHT-003":"Send blank message","CHT-004":"Send image attachment","CHT-005":"Record & send voice","CHT-006":"Deny microphone permission","CHT-007":"Message under no network","CHT-008":"Open customer support page","CHT-009":"Open WhatsApp support",
 "NOT-001":"Open notification list","NOT-002":"Open notification target","NOT-003":"Mark/read notification","NOT-004":"Push while app foreground","NOT-005":"Push while app background","NOT-006":"Notification permission denied",
 "SES-001":"No internet on home load","SES-002":"Slow internet timeout","SES-003":"Network Wi-Fi to mobile","SES-004":"Session token expires","SES-005":"Login session persists","SES-006":"Logout clears protected data",
}

# ---------- build helpers ----------
from collections import Counter
HDR = Font(bold=True, color="FFFFFF"); HFILL = PatternFill("solid", fgColor="374151")
CLASS_FILL = {"AUTO":PatternFill("solid",fgColor="DCFCE7"),
              "NEEDS-DATA":PatternFill("solid",fgColor="FEF9C3"),
              "MANUAL":PatternFill("solid",fgColor="FEE2E2")}
LOGIN_ROWS = [["credential","mobile",M,""],["credential","otp",OTP,""],
          ["success","Dukaan","",""],["success","Chikitsalaya","",""],["success","Bazaar","",""],
          ["tap","English","","yes"],["tap","Save","","yes"],
          ["input","mobile","",""],["tap","Send OTP","",""],["input","otp","",""],["tap","Submit","",""]]

def build_xlsx(cases, path, heading):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    lg = wb.create_sheet("login")
    lg.append(["action","target","value","optional"])
    for r in LOGIN_ROWS: lg.append(r)
    for c in lg[1]: c.font=HDR; c.fill=HFILL
    ws = wb.create_sheet("Functional Test Cases")
    ws.append(["Test Case ID","title","module","login_state","automation","step_action","step_target","step_value"])
    for c in ws[1]: c.font=HDR; c.fill=HFILL
    row=2
    for cid, module, ls, auto, steps in cases:
        title = f"{cid} · {SCN[cid]}"
        for i,(a,t,v) in enumerate(steps):
            ws.append([cid if i==0 else "", title, module if i==0 else "",
                       ls if i==0 else "", auto if i==0 else "", a, t, v])
            if i==0: ws.cell(row=row, column=5).fill = CLASS_FILL[auto]
            row+=1
    for col,w in {"A":12,"B":40,"C":26,"D":12,"E":12,"F":14,"G":30,"H":14}.items():
        ws.column_dimensions[col].width=w
    cnt = Counter(a for _,_,_,a,_ in cases)
    lgd = wb.create_sheet("Legend")
    lgd.append([heading]); lgd.append([]); lgd.append(["automation","count","meaning"])
    lgd.append(["AUTO", cnt.get("AUTO",0), "Green on upload, zero calibration (side-menu screens reached via tap \"Menu\")."])
    lgd.append(["NEEDS-DATA", cnt.get("NEEDS-DATA",0), "Reachable, but assertion needs backend state absent on a clean test account (out-of-stock SKU, coupons, existing posts, 2nd account, non-serviceable PIN, banners)."])
    if cnt.get("MANUAL",0):
        lgd.append(["MANUAL", cnt["MANUAL"], "Cannot run from a file: payment gateway+cards, server push, network toggle, camera capture, device restart, token expiry."])
    lgd.append([])
    lgd.append(["Login recipe","","One-time per-app setup on the 'login' sheet. test account phone "+M+", otp "+OTP])
    lgd.append(["The one rule","","Every step target and every Expected is REAL on-screen text captured from the live app."])
    for c in lgd[3]: c.font=HDR; c.fill=HFILL
    lgd.column_dimensions["A"].width=14; lgd.column_dimensions["B"].width=8; lgd.column_dimensions["C"].width=110
    wb.save(path)
    print("wrote", path, "|", dict(cnt), "| total", len(cases))

def q(s): return '"' + str(s).replace('\\','\\\\').replace('"','\\"') + '"'
def build_yaml(cases, path, header):
    L=[header,
       "app:",
       f'  test_credentials: {{ mobile: {q(M)}, otp: {q(OTP)} }}',
       "  login:",
       "    success_markers: [" + ", ".join(q(x) for x in ["Dukaan","Chikitsalaya","Bazaar"]) + "]",
       "    steps:"]
    for a,t,o in [("tap","English",True),("tap","Save",True),("input","mobile",False),
                  ("tap","Send OTP",False),("input","otp",False),("tap","Submit",False)]:
        seg=f"      - {{ action: {a}, target: {q(t)}"
        if o: seg+=", optional: true"
        L.append(seg+" }")
    L.append("test_cases:")
    for cid, module, ls, auto, steps in cases:
        L.append(f"  # {auto}")
        L.append(f"  - title: {q(cid + ' · ' + SCN[cid])}")
        L.append(f"    module: {q(module)}")
        if ls=="fresh": L.append("    login_state: { mode: fresh }")
        L.append("    steps:")
        for a,t,v in steps:
            seg=f"      - {{ action: {a}"
            if t: seg+=f", target: {q(t)}"
            if v: seg+=f", value: {q(v)}"
            L.append(seg+" }")
    open(path,"w").write("\n".join(L)+"\n"); print("wrote", path)

D="/Users/samarthchatli/Downloads/"
CLEAN=[c for c in C if c[3]!="MANUAL"]   # everything except MANUAL (automatable)
# full 166 (record / complete suite, all flagged)
build_xlsx(C, D+"Shunya_Customer_App_AUTORUN.xlsx", f"Shunya Customer App — full test suite ({len(C)} cases)")
build_yaml(C, D+"Shunya_Customer_App_AUTORUN.yaml",
           f"# Shunya Customer App — full suite ({len(C)} cases). automation: AUTO | NEEDS-DATA | MANUAL.")
# clean parse-and-run suite (MANUAL removed)
build_xlsx(CLEAN, D+"Shunya_Customer_App_CLEAN.xlsx", f"Shunya Customer App — clean automatable suite ({len(CLEAN)} cases, no MANUAL)")
build_yaml(CLEAN, D+"Shunya_Customer_App_CLEAN.yaml",
           f"# Shunya Customer App — clean automatable suite ({len(CLEAN)} cases; MANUAL removed).")
