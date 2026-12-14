# WaterLeak SL - User Manual

## Citizens (no account needed)
1. Open the WaterLeak SL site on your phone. To install it, use the browser menu → **Add to Home screen**.
2. Choose your language at the top (English / සිංහල / தமிழ்).
3. **Take a photo** of the leak. The AI checks it and fills in the type, size and a short description. You can change any of them.
4. **Check the location.** The blue pin uses your GPS; the circle shows how accurate it is. If it is wrong, drag the pin or search an address.
5. If a red dot appears within 50 m you will be asked **"Is it the same leak?"** - answer Yes to add your report to it.
6. Choose the road type and whether a hospital or school is nearby, add a phone or email if you want updates, and press **Send report**.
7. Keep your **tracking ID** (for example `WL-3F9A1C`). Enter it under **Track a report** to see the status.

## Officers
1. Open `/staff.html` and log in.
2. The **Fix First queue** lists open leaks, highest priority first. Use the filters for status, priority, district, type and dates. The map colours match the priority.
3. Press **Open** on a leak to see photos, AI results, the reasons for the score, the ML suggestion, notes and work orders.
4. For reports marked **Needs manual review**, press **Real leak** or **Not a leak - reject**.
5. **Assign crew** creates a work order. **Override priority** needs a band and a reason - the reason is saved and teaches the ML model.
6. **Navigate to leak** opens Google Maps directions.
7. The **Statistics & heatmap** tab shows counts, average repair time, the heatmap, hotspots and the activity log.

## Repair crews
1. Log in - you see only the jobs assigned to you.
2. Open a job, use **Navigate to leak**, then press **Mark In Progress** when you start.
3. After the repair, take an **after-repair photo at the repair site** and press **Mark Resolved**. If the AI still sees a leak, the job stays open. If the photo's GPS shows it was taken more than 100 m from the leak, it is refused. Crews are asked for their phone location; the distance is saved with the repair for the officer.
4. Add notes (for example "road closed, use the side lane") for the officer.

## Administrators
The **Admin** tab shows AI performance, how often officers agree with the priority score (target 80%),
all overrides, the notification outbox and the users. You can add users, switch users off,
**reset a user's password** (for example when a crew member forgot it) and **Retrain** the ML model
with the officers' feedback.

## Everyone with a staff account
- Change your password in the **My account** tab. New passwords need 8+ characters with letters and numbers.
  Your other devices are signed out.
- While you still use a demo password (for example `officer123`), a warning is shown at the top of the page.
- After 5 wrong passwords in a row the account is locked for 10 minutes.
- A sign-in lasts 8 hours; after that you are asked to sign in again.
