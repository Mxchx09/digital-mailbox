# Datenschutzerklärung (Vorlage)

> **Vorlage für Betreiber.** Dieser Text beschreibt, was die Software tatsächlich tut (geprüft am Quellcode). Jede Schule betreibt das Postfach auf ihrem eigenen Server und ist die **Verantwortliche** im Sinne der DSGVO. Platzhalter in `[eckigen Klammern]` müssen vor dem Einsatz ausgefüllt werden. Lasst den fertigen Text von der Schulleitung bzw. dem Datenschutzbeauftragten der Bildungsdirektion prüfen. Das ist keine Rechtsberatung.
>
> Auf der Website kann dieser Text als Seite `/datenschutz` eingebunden werden. Die Hinweise für Betreiber am Ende gehören nicht auf die Seite.

## 1. Verantwortliche Stelle

[Name der Schule], [Anschrift], [PLZ Ort]
E-Mail: [Kontakt-Mail der Schule]
Telefon: [Telefon]
Datenschutzbeauftragte/r: [Name und Kontakt, z. B. der Bildungsdirektion]

Das Schul-Postfach wird von der Schule selbst betrieben. Die Entwickler der Software ([Gesellschaftsname] GesbR) haben keinen Zugriff auf die Daten.

## 2. Worum es geht

Mit dem Schul-Postfach können Schülerinnen und Schüler anonym Nachrichten an die Schülervertretung, Vertrauenspersonen oder die Schulleitung schicken und mit den Empfängern anonym schreiben. Du brauchst dazu kein Konto und gibst keinen Namen an.

## 3. Welche Daten verarbeitet werden

**Wenn du eine Nachricht schickst, speichern wir:**

- den Text deiner Nachricht
- den gewählten Empfänger und das gewählte Thema
- das Datum der Nachricht (nur das Datum, keine Uhrzeit)
- einen Prüfwert (Hash) deines Codes. Der Code selbst wird nicht gespeichert. Er wird dir einmal angezeigt, und nur du kennst ihn.
- spätere Antworten im Chat zu deiner Nachricht (Text und Datum) sowie den Bearbeitungsstatus und eine interne Notiz der Empfänger

**Was wir nicht speichern:** deinen Namen, deine Klasse, deine IP-Adresse, deine E-Mail-Adresse, dein Gerät oder deinen Browser. Die Software speichert keine IP-Adressen und wertet keine IP-Adressen aus. Es gibt keine Werbung, keine Analyse- oder Tracking-Werkzeuge und keine externen Dienste (Schriftarten und Skripte werden vom eigenen Server geladen).

**Technisch kurzfristig im Arbeitsspeicher (nicht dauerhaft gespeichert):**

- Prüfwerte der zuletzt gesendeten Texte für ca. eine Stunde, um doppelt abgeschickte Nachrichten zu erkennen
- Zeitstempel der letzten Anfragen, ohne Zuordnung zu einer Person, um Überlastung und Missbrauch zu begrenzen

Diese Werte verschwinden beim Neustart des Servers.

**Empfänger-Zugänge** (Schülervertretung, Vertrauenspersonen, Schulleitung): Für Personen, die Nachrichten bearbeiten, speichern wir einen Benutzernamen, einen Passwort-Hash, die zugeordneten Bereiche und optional eine E-Mail-Adresse für Benachrichtigungen. Diese Zugänge werden von der Schule vergeben.

## 4. Cookies

Das Schul-Postfach verwendet nur ein **technisch notwendiges Cookie** (Sitzungs-Cookie). Es schützt Formulare vor Fälschung (CSRF-Schutz) und hält Empfänger angemeldet. Es enthält keinen Namen und kein Tracking. [Laufzeit prüfen und eintragen.] Für technisch notwendige Cookies ist keine Einwilligung nötig. Es gibt keine Cookies, für die ein Banner nötig wäre.

## 5. Server-Protokolle

Der Webserver der Schule (Reverse-Proxy) kann technisch bedingt Zugriffe protokollieren (zum Beispiel IP-Adresse, Zeit, aufgerufene Seite). Die Software selbst speichert diese Daten nicht. [Die Schule legt fest: Protokolle werden nicht geführt / werden nach [Anzahl] Tagen gelöscht und nur zur Fehlersuche und Abwehr von Angriffen verwendet.]

## 6. Zwecke und Rechtsgrundlage

- **Zweck:** anonyme Kommunikation zwischen Schülerinnen und Schülern und den Vertrauensstellen der Schule, um Probleme, Beschwerden und Vorschläge zu bearbeiten.
- **Rechtsgrundlage:** [Die Schule prüft und trägt ein, zum Beispiel: Wahrnehmung einer Aufgabe im öffentlichen Interesse (Art. 6 Abs. 1 lit. e DSGVO) in Verbindung mit dem schulischen Auftrag zur Betreuung und Beratung; und/oder Einwilligung (Art. 6 Abs. 1 lit. a DSGVO) durch das freiwillige Absenden der Nachricht. Bei Schülerinnen und Schülern unter 14 Jahren ist die Einwilligungsfrage mit der Bildungsdirektion zu klären.]
- Wenn du in deiner Nachricht besondere Kategorien von Daten angibst (zum Beispiel Gesundheit), erfolgt die Verarbeitung auf Grundlage deiner freiwilligen Angabe. Schreibe nur, was du teilen möchtest.

## 7. Wer die Daten sieht

Deine Nachricht sehen nur die Personen, die der gewählten Stelle zugeordnet sind (zum Beispiel die Schülervertretung oder die Direktion), und die Administratoren der Schule (EDV), soweit sie technisch Zugriff auf die Datenbank haben. Es gibt keine Weitergabe an Dritte und keine Übermittlung in Länder außerhalb der EU. Benachrichtigungs-E-Mails gehen nur an die Empfänger, nie an dich. Sie enthalten [nur einen Hinweis auf neue Nachrichten / keinen Nachrichtentext, bitte prüfen].

## 8. Speicherdauer

Nachrichten werden [nach Erledigung nach [Anzahl] Monaten / spätestens nach [Anzahl] Monaten / am Ende des Schuljahres] gelöscht. Die Schule führt die Löschung regelmäßig durch (die Software enthält dazu den Befehl `flask --app app purge --days N`). Datensicherungen werden nach [Anzahl] Tagen überschrieben. Empfänger-Zugänge werden gelöscht, wenn sie nicht mehr gebraucht werden.

## 9. Deine Rechte

Du hast nach der DSGVO das Recht auf Auskunft, Berichtigung, Löschung, Einschränkung der Verarbeitung, Datenübertragbarkeit und Widerspruch, soweit sie auf die gespeicherten Daten anwendbar sind.

Beachte: Weil das Postfach bewusst anonym ist, können wir eine Nachricht nicht dir zuordnen. Wir können sie nur identifizieren, wenn du uns deinen **Code** nennst. Mit dem Code kannst du deine Nachricht jederzeit selbst im Bereich "Antwort abholen" ansehen. Wenn du die Löschung möchtest, wende dich unter Angabe deines Codes an [Kontakt]. [Die Schule prüft, wie eine Löschung mit Code technisch erfolgt.]

Wenn du der Meinung bist, dass die Verarbeitung gegen Datenschutzrecht verstößt, kannst du dich bei der **österreichischen Datenschutzbehörde** beschweren (Barichgasse 40-42, 1030 Wien, [www.dsb.gv.at](https://www.dsb.gv.at)).

## 10. Datensicherheit

Die Verbindung zum Postfach ist verschlüsselt (HTTPS). Codes und Passwörter werden nur als Hash gespeichert. Die Seite wird ohne Zwischenspeicherung im Browser ausgeliefert und gibt keine Herkunftsdaten an andere Seiten weiter. Die Server der Schule sind durch [Maßnahmen der Schule] geschützt.

## 11. Änderungen

Wir passen diese Erklärung an, wenn sich das Postfach ändert. Stand: 16.12.2026.

---

## Hinweise für Betreiber (nicht auf die Seite übernehmen)

1. **Cookie:** Das Postfach setzt ein Sitzungs-Cookie mit CSRF-Token, auch für Schüler auf den Formularseiten. Die Aussage "keine Cookies" wäre daher falsch.
2. **Zugriff der Schul-EDV:** Admins mit Zugriff auf Server und Datenbank sehen Nachrichtentexte. Das ist in Abschnitt 7 benannt und der Schule bewusst zu machen.
3. **Offene Punkte vor dem Einsatz:** Cookie-Laufzeit, Mailinhalt der Benachrichtigungen, Löschung per Code, Rechtsgrundlage, Altersgrenze 14, Server-Protokolle des Reverse-Proxys, HTTPS.
4. **Impressum:** Kommt als eigene Seite pro Schule (Medieninhaber, Anschrift, Kontakt, grundlegende Richtung).
5. Siehe auch [TERMS.md](TERMS.md) (Nutzungsbedingungen).
