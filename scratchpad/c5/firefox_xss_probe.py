import os, time
from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

o = Options()
o.add_argument("--headless")
o.binary_location = "/usr/bin/firefox-esr"
o.set_capability("unhandledPromptBehavior", "ignore")
gecko = os.environ.get("GECKO", "/home/agent/geckodriver")
d = webdriver.Firefox(options=o, service=Service(executable_path=gecko))
try:
    try:
        d.get("data:text/html,<script>alert(1)</script>")
    except Exception as e:
        print("get-exc", type(e).__name__)
    deadline = time.time() + 6
    ok = False
    while time.time() < deadline:
        try:
            a = d.switch_to.alert
            print("XSS_CONFIRMED dialog_text=", a.text)
            a.accept()
            ok = True
            break
        except Exception:
            time.sleep(0.25)
    if not ok:
        print("NO_DIALOG")
finally:
    d.quit()
