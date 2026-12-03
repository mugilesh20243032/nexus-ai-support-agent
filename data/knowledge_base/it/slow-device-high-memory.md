# Slow or freezing laptop: high memory use

## Symptoms
Applications freeze or stop responding, typing lags, the fan runs constantly. Task Manager or the diagnostics show memory above 85% and one application using several gigabytes.

## Likely causes
A memory leak in a long-running application (Teams, Chrome and Outlook are the most common), too many browser tabs, or a stuck add-in. A leak grows over hours or days until the system starts paging to disk.

## Fix
Ask the employee to save open work, then restart the application that uses the most memory. This is a moderate-risk action (R2) and needs an explicit approval because unsaved work in that application can be lost. After the restart, memory should fall below 85% and the application should respond again.

## If it comes back
A leak that returns within a day needs an application repair or reinstall by an endpoint engineer (desktop_support, application_support).
