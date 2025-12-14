import smtplib
import configparser
import threading
import time
from email.message import EmailMessage
from firebase_admin import db, credentials, initialize_app
from firebase_admin.auth import get_user

config = configparser.ConfigParser()
config.read('config.ini')

try:
    cred = credentials.Certificate(config['firebase']['service_account'])
    initialize_app(cred, {'databaseURL': config['firebase']['db_url']})
    print("Firebase initialized successfully")
except Exception as e:
    print(f"Firebase init error: {str(e)}")
    exit(1)

EMAIL_USER = config['email']['user']
EMAIL_PASS = config['email']['password']

class SensorMonitor:
    def __init__(self):
        self.parameter_alerts = {}
        self.timestamp_tracker = {}
        self.last_stale_alert_time = {}
        self.back_alert_sent = {} 
        self.ref = db.reference('Sensors')
        self.lock = threading.Lock()
        self.param_names = {
            'temperatureData': 'Temperature',
            'humidityData': 'Humidity',
            'luxData': 'Light',
            'soilMoistureData': 'Soil Moisture'
        }
    def get_all_sensors(self):
        try:
            data = self.ref.get() or {}
            sensors = {}

            if isinstance(data, list):
                for idx, item in enumerate(data):
                    if item:
                        sensor_id = str(idx)
                        sensors[sensor_id] = item
            else:
                for sensor_id, item in data.items():
                    if item:
                        sensors[sensor_id] = item
            return sensors
        except Exception as e:
            print(f"Get sensors error: {str(e)}")
            return {}

    def check_sensor_states(self):
            with self.lock:
                try:
                    current_time = time.time()
                    sensors = self.get_all_sensors()
                    stale_threshold = config.getint('alert', 'sensor_stale_seconds', fallback=600)

                    for sensor_id, sensor_data in sensors.items():
                        if not isinstance(sensor_data, dict):
                            continue

                        current_ts = sensor_data.get('timestamp')
                        tracker_entry = self.timestamp_tracker.get(sensor_id, (None, 0, 0))
                        last_ts, last_change, consecutive_changes = tracker_entry

                        if current_ts != last_ts:
                            new_consecutive = consecutive_changes + 1
                            self.timestamp_tracker[sensor_id] = (current_ts, current_time, new_consecutive)
                            is_stale = False

                            required_consecutive = config.getint('alert', 'consecutive_online_checks', fallback=5)
                            if new_consecutive >= required_consecutive:
                                if not self.back_alert_sent.get(sensor_id, False):
                                    self.send_sensor_back_alert(sensor_id, sensor_data)
                                    self.back_alert_sent[sensor_id] = True
                        else:
                            self.timestamp_tracker[sensor_id] = (current_ts, last_change, 0)
                            time_since_change = current_time - last_change
                            is_stale = time_since_change > stale_threshold

                            if is_stale:
                                self.back_alert_sent[sensor_id] = False

                        if not is_stale:
                            self._check_parameters(sensor_id, sensor_data, current_time)
                        else:
                            last_alert = self.last_stale_alert_time.get(sensor_id, 0)
                            stale_cooldown = config.getint('alert', 'stale_alert_cooldown', fallback=86400)
                            if current_time - last_alert >= stale_cooldown:
                                self.send_stale_alert(sensor_id, sensor_data)
                                self.last_stale_alert_time[sensor_id] = current_time

                except Exception as e:
                    print(f"Check error: {str(e)}")


    def check_sensor_states(self):
        with self.lock:
            try:
                current_time = time.time()
                sensors = self.get_all_sensors()
                stale_threshold = config.getint('alert', 'sensor_stale_seconds', fallback=600)

                for sensor_id, sensor_data in sensors.items():
                    if not isinstance(sensor_data, dict):
                        continue

                    current_ts = sensor_data.get('timestamp')
                    tracker_entry = self.timestamp_tracker.get(sensor_id, (None, 0, 0))
                    last_ts, last_change, consecutive_changes = tracker_entry

                    if current_ts != last_ts:
                        new_consecutive = consecutive_changes + 1
                        self.timestamp_tracker[sensor_id] = (current_ts, current_time, new_consecutive)
                        is_stale = False

                        required_consecutive = config.getint('alert', 'consecutive_online_checks', fallback=5)
                        if new_consecutive >= required_consecutive:

                            if not self.back_alert_sent.get(sensor_id, False):
                                self.send_sensor_back_alert(sensor_id, sensor_data)
                                self.back_alert_sent[sensor_id] = True
                    else:
                        self.timestamp_tracker[sensor_id] = (current_ts, last_change, 0)
                        time_since_change = current_time - last_change
                        is_stale = time_since_change > stale_threshold

                        if is_stale:
                            self.back_alert_sent[sensor_id] = False

                    if not is_stale:
                        self._check_parameters(sensor_id, sensor_data, current_time)
                    else:
                        last_alert = self.last_stale_alert_time.get(sensor_id, 0)
                        stale_cooldown = config.getint('alert', 'stale_alert_cooldown', fallback=86400)
                        if current_time - last_alert >= stale_cooldown:
                            self.send_stale_alert(sensor_id, sensor_data)
                            self.last_stale_alert_time[sensor_id] = current_time

            except Exception as e:
                print(f"Check error: {str(e)}")


    def send_stale_alert(self, sensor_id, sensor_data):
            plant_nickname, plant_data = self._get_plant_data(sensor_id)
            if not plant_data:
                print(f"Sensor {sensor_id}: Cannot send stale alert - no plant configuration")
                return

            user_email = self._get_user_email(sensor_id)
            if not user_email:
                print(f"Sensor {sensor_id}: No email found for stale alert")
                return

            try:
                species = plant_data.get('species', 'Unknown Plant')
                last_ts = sensor_data.get('timestamp', 'unknown')

                html_content = f"""
                <html>
                <head>
                <style>
                    /* ... [Use same CSS styles as _send_alert] ... */
                </style>
                </head>
                <body>
                    <div class="container">
                        <div class="header">
                            <h1>🌿 PlantPal Alert</h1>
                            <h2>{plant_nickname.title()} - {species}</h2>
                        </div>
                        <div class="content">
                            <h3>⚠️ Sensor Connection Lost</h3>
                            <p>Last received update was at {last_ts}</p>
                            <div class="alert-item not-ideal">
                                <div class="parameter">Sensor Status</div>
                                <div class="status not-ideal">🔴 Offline - No Updates</div>
                                <div>Time since last update: 10+ minutes</div>
                            </div>
                        </div>
                        <div class="footer">
                            <p>Best wishes,<br>The PlantPal Team 🌱</p>
                        </div>
                    </div>
                </body>
                </html>
                """

                text_content = f"""PlantPal Sensor Alert!

    Your {plant_nickname.title()} ({species}) sensor is offline:
    - Last update: {last_ts}
    - Time since last update: 10+ minutes

    Please check sensor connectivity.

    Best wishes,
    The PlantPal Team 🌱"""

                msg = EmailMessage()
                msg['Subject'] = f"{plant_nickname.title()} - {species} [Sensor Offline]"
                msg['From'] = EMAIL_USER
                msg['To'] = user_email
                msg.set_content(text_content)
                msg.add_alternative(html_content, subtype='html')

                with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
                    server.login(EMAIL_USER, EMAIL_PASS)
                    server.send_message(msg)
                print(f"Stale alert sent to {user_email}")

            except Exception as e:
                print(f"Stale alert error: {str(e)}")



    def _send_alert(self, sensor_id, sensor_data, items, is_param_alert):
        plant_nickname, plant_data = self._get_plant_data(sensor_id)
        if not plant_data or not plant_nickname:
            print(f"Sensor {sensor_id}: Alert canceled - no plant configuration")
            return

        user_email = self._get_user_email(sensor_id)
        if not user_email:
            print(f"Sensor {sensor_id}: No email found for alert")
            return

        unit_map = {
            'temperatureData': '°C',
            'humidityData': '%',
            'luxData': ' lux',
            'soilMoistureData': '%'
        }

        try:
            species = plant_data.get('species', 'Unknown Species')
            alert_details = []

            for param, value, min_val, max_val in items:
                param_readable = self.param_names.get(param, param)
                unit = unit_map.get(param, '')

                if value < min_val:
                    value_status = "🌱 Too Low - Needs Attention"
                    status_class = "not-ideal"
                elif value > max_val:
                    value_status = "🌱 Too High - Needs Attention"
                    status_class = "not-ideal"
                else:
                    value_status = "🌿 Within Range - Ideal"
                    status_class = "ideal"

                alert_details.append({
                    'parameter': param_readable,
                    'value': f"{value:.1f}",
                    'unit': unit,
                    'status': value_status,
                    'class': status_class,
                    'range': f"{min_val:.1f}-{max_val:.1f}{unit}"
                })

            html_content = f"""
            <html>
            <head>
            <style>
                body {{
                    font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
                    color: #2c3e50;
                    margin: 0;
                    padding: 20px;
                    background-color: #f4f7f6;
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    background: white;
                    border-radius: 10px;
                    overflow: hidden;
                    box-shadow: 0 2px 10px rgba(0,0,0,0.1);
                }}
                .header {{
                    background: #27ae60;
                    padding: 30px;
                    color: white;
                    text-align: center;
                }}
                .content {{
                    padding: 30px;
                }}
                .alert-item {{
                    margin-bottom: 25px;
                    padding: 20px;
                    background: #f8f9fa;
                    border-radius: 8px;
                    border-left: 4px solid;
                }}
                .alert-item.ideal {{ border-color: #27ae60; }}
                .alert-item.not-ideal {{ border-color: #e74c3c; }}
                .parameter {{
                    font-size: 18px;
                    color: #2c3e50;
                    margin-bottom: 8px;
                }}
                .status {{
                    font-weight: 600;
                    margin: 10px 0;
                }}
                .ideal {{ color: #27ae60; }}
                .not-ideal {{ color: #e74c3c; }}
                .footer {{
                    text-align: center;
                    padding: 20px;
                    color: #7f8c8d;
                    font-size: 14px;
                }}
            </style>
            </head>
            <body>
                <div class="container">
                    <div class="header">
                        <h1>🌿 PlantPal Alert</h1>
                        <h2>{plant_nickname.title()} - {species}</h2>
                    </div>

                    <div class="content">
                        <h3>{'⚠️ Attention Needed' if is_param_alert else '✅ Conditions Normalised'}</h3>
                        <p>{'Your plant requires attention:' if is_param_alert else 'Your plant conditions are now normal:'}</p>

                        {"".join(f'''
                        <div class="alert-item {item['class']}">
                            <div class="parameter">{item['parameter']}</div>
                            <div>Current Value: {item['value']}{item['unit']}</div>
                            <div class="status {item['class']}">{item['status']}</div>
                            <div>Ideal Range: {item['range']}{item['unit']}</div>
                        </div>
                        ''' for item in alert_details)}
                    </div>

                    <div class="footer">
                        <p>Best wishes,<br>The PlantPal Team 🌱</p>
                        <p>This is an automated message - please do not reply</p>
                    </div>
                </div>
            </body>
            </html>
            """

            text_content = [
                f"PlantPal Alert: {plant_nickname.title()} - {species}",
                "",
                "Alert Details:",
                *[f"{item['parameter']}: {item['value']}{item['unit']} ({item['status']}) | Ideal: {item['range']}{item['unit']}"
                for item in alert_details],
                "",
                "Best wishes,\nThe PlantPal Team 🌱"
            ]

            msg = EmailMessage()
            msg['Subject'] = f"{plant_nickname.title()} - {species} [Sensor Alert]"
            msg['From'] = EMAIL_USER
            msg['To'] = user_email

            msg.set_content('\n'.join(text_content))
            msg.add_alternative(html_content, subtype='html')

            with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
                server.login(EMAIL_USER, EMAIL_PASS)
                server.send_message(msg)

            print(f"Alert sent to {user_email}")

        except Exception as e:
            print(f"Email error: {str(e)}")
    def _get_plant_data(self, sensor_id):
            try:
                users_ref = db.reference('users')
                all_users = users_ref.get() or {}

                for user_uid, user_data in all_users.items():
                    plants = user_data.get('plants', {})
                    for plant_nickname, plant_data in plants.items():
                        iot_id = str(plant_data.get('IotId', '')).strip().lower()
                        if iot_id in ['none', 'null', 'undefined', '']:
                            continue
                        if iot_id == str(sensor_id):
                            return (plant_nickname.title(), plant_data)
                return (None, None)
            except Exception as e:
                print(f"Plant data error: {str(e)}")
                return (None, None)

    def _get_user_email(self, sensor_id):
        try:
            users_ref = db.reference('users')
            all_users = users_ref.get() or {}

            for user_uid, user_data in all_users.items():
                plants = user_data.get('plants', {})
                for plant_id, plant_data in plants.items():
                    iot_id = str(plant_data.get('IotId', '')).strip().lower()
                    if iot_id == str(sensor_id) and iot_id not in ['none', 'null', 'undefined', '']:
                        user = get_user(user_uid)
                        return user.email
            return None
        except Exception as e:
            print(f"Email lookup error: {str(e)}")
            return None

    def _check_parameters(self, sensor_id, sensor_data, current_time):
        plant_nickname, plant_data = self._get_plant_data(sensor_id)
        if not plant_data:
            print(f"Sensor {sensor_id}: No valid plant configuration found")
            return

        params = {
            'temperatureData': ('min_temp', 'max_temp'),
            'humidityData': ('min_env_humid', 'max_env_humid'),
            'soilMoistureData': ('min_soil_moist', 'max_soil_moist'),
            'luxData': ('min_light_lux', 'max_light_lux')
        }

        alerts = []
        resolved = []

        for param, (min_key, max_key) in params.items():
            value = sensor_data.get(param)
            if value is None:
                continue

            try:
                min_val = float(plant_data.get(min_key, 0))
                max_val = float(plant_data.get(max_key, 0))
                num_value = float(value)

                if min_val >= max_val:
                    print(f"Sensor {sensor_id}: Invalid range for {param} ({min_val}-{max_val})")
                    continue

                alert_key = f"{sensor_id}-{param}"
                alert_data = self.parameter_alerts.get(alert_key, {})
                is_delayed = param in ['temperatureData', 'humidityData', 'luxData']
                is_water = param == 'soilMoistureData'

                if is_delayed:
                    cooldown_until = alert_data.get('cooldown_until', 0)
                    if current_time < cooldown_until:
                        continue

                    last_check = alert_data.get('last_check', 0)
                    param_check_interval = config.getint('alert', 'param_check_interval', fallback=3600)
                    if current_time - last_check >= param_check_interval:
                        if min_val <= num_value <= max_val:
                            if alert_data.get('consecutive', 0) > 0:
                                resolved.append((param, num_value, min_val, max_val))
                            alert_data['consecutive'] = 0
                            alert_data['last_check'] = current_time
                            self.parameter_alerts[alert_key] = alert_data
                        else:
                            consecutive = alert_data.get('consecutive', 0) + 1
                            alert_data['consecutive'] = consecutive
                            alert_data['last_check'] = current_time
                            self.parameter_alerts[alert_key] = alert_data

                            consecutive_required = config.getint('alert', 'consecutive_checks', fallback=14)
                            if consecutive >= consecutive_required:
                                alerts.append((param, num_value, min_val, max_val))
                                cooldown_sustained = config.getint('alert', 'cooldown_sustained', fallback=86400)
                                alert_data['cooldown_until'] = current_time + cooldown_sustained
                                alert_data['consecutive'] = 0
                                self.parameter_alerts[alert_key] = alert_data
                elif is_water:
                    if min_val <= num_value <= max_val:
                        if alert_key in self.parameter_alerts:
                            resolved.append((param, num_value, min_val, max_val))
                            del self.parameter_alerts[alert_key]
                        continue

                    alert_data = self.parameter_alerts.get(alert_key, {})
                    cooldown_until = alert_data.get('cooldown_until', 0)
                    if current_time < cooldown_until:
                        continue

                    last_alert = alert_data.get('last_alert', 0)
                    soil_alert_interval = config.getint('alert', 'soil_moisture_alert_interval', fallback=60)
                    if (current_time - last_alert) >= soil_alert_interval:
                        alerts.append((param, num_value, min_val, max_val))
                        soil_cooldown = config.getint('alert', 'soil_moisture_cooldown', fallback=86400)
                        alert_data.update({
                            'last_alert': current_time,
                            'cooldown_until': current_time + soil_cooldown
                        })
                        self.parameter_alerts[alert_key] = alert_data

            except Exception as e:
                print(f"Param check error: {str(e)}")

        if alerts:
            self._send_alert(sensor_id, sensor_data, alerts, True)
        if resolved:
            self._send_alert(sensor_id, sensor_data, resolved, False)

    def _get_plant_data(self, sensor_id):
        try:
            users_ref = db.reference('users')
            all_users = users_ref.get() or {}

            sensor_id_clean = str(sensor_id).strip().lower()

            for user_uid, user_data in all_users.items():
                plants = user_data.get('plants', {})
                for plant_nickname, plant_data in plants.items():
                    iot_id = str(plant_data.get('IotId', '')).strip().lower()
                    if iot_id in ['none', 'null', 'undefined', '']:
                        continue
                    if iot_id == sensor_id_clean:
                        return (plant_nickname.title(), plant_data)
            return (None, None)
        except Exception as e:
            print(f"Plant data error: {str(e)}")
            return (None, None)

    def _get_user_email(self, sensor_id):
        try:
            users_ref = db.reference('users')
            all_users = users_ref.get() or {}

            sensor_id_clean = str(sensor_id).strip().lower()

            for user_uid, user_data in all_users.items():
                plants = user_data.get('plants', {})
                for plant_nickname, plant_data in plants.items():
                    iot_id = str(plant_data.get('IotId', '')).strip().lower()
                    if iot_id == sensor_id_clean and iot_id not in ['none', 'null', 'undefined', '']:
                        user = get_user(user_uid)
                        return user.email
            return None
        except Exception as e:
            print(f"Email lookup error: {str(e)}")
            return None

def main():
    monitor = SensorMonitor()

    def periodic_check():
        while True:
            monitor.check_sensor_states()
            main_loop_interval = config.getint('alert', 'main_loop_interval', fallback=60)
            time.sleep(main_loop_interval)

    check_thread = threading.Thread(target=periodic_check)
    check_thread.daemon = True
    check_thread.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Exiting...")

if __name__ == '__main__':
    main()

