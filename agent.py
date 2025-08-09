# naruto-agent/agent.py

import os
import requests
import ssl
import time
import schedule
import pprint
from datetime import datetime, timedelta
from cvpysdk.commcell import Commcell
from cvpysdk.exception import SDKException
from dotenv import load_dotenv
from pyVim import connect
from pyVmomi import vim
import collections
import requests
import json
from constants import log_file_map
import threading


# Load environment variables from the .env file in the current folder
load_dotenv()

# Function to log into Commvault
def login_commvault():
    try:
        commcell = Commcell(
            os.getenv("CV_WEBSERVER_HOSTNAME"),
            os.getenv("CV_USERNAME"),
            os.getenv("CV_PASSWORD")
        )
        print("Naruto: Successfully logged in to CommServe.")
        return commcell
    except SDKException as e:
        print(f"Naruto ERROR: Could not connect to Commvault: {e}")
        return None


def get_commvault_jobs():

    # Connects to the local CommServe, fetches recent backup jobs,
    # and processes them into a clean format.

    try:
        commcell = login_commvault()
        print("Naruto: Successfully logged in to CommServe.")

        from_time = int(datetime.timestamp(datetime.now() - timedelta(hours=24)))
        
        # Query the CommServe for all jobs of type 'backup' from our calculated time.
        job_list = commcell.job_controller.all_jobs(from_time=from_time, job_type='backup')
        print(f"Naruto: Found {len(job_list)} jobs in the last 24 hours.")

        def parse_timestamp(time_value):
            # Default to the current time if parsing fails for any reason
            default_time = datetime.utcnow().isoformat() + "Z"
            if not time_value:
                return default_time
            
            # Case 1: The value is already a standard UTC string (e.g., '2025-08-05T10:00:00Z')
            if isinstance(time_value, str) and time_value.endswith('Z'):
                return time_value
            
            # Case 2: The value is a Unix timestamp (integer or float)
            if isinstance(time_value, (int, float)):
                if time_value > 0:
                    return datetime.fromtimestamp(time_value).isoformat() + "Z"
            
            return default_time
        
        commcell.logout()
        print("Naruto: Successfully logged out from CommServe.")
        
        # --- NEW: Data Processing Logic ---
        processed_jobs = []
        for job_id, job_props in job_list.items():
            processed_jobs.append({
                "job_id": int(job_id),
                "status": job_props.get('status', 'N/A'),
                "start_time": parse_timestamp(job_props.get('job_start_time')),
                "end_time": parse_timestamp(job_props.get('end_time_utc')),
                "subclient": job_props.get('subclient', 'N/A')
            })
        return processed_jobs

    except SDKException as e:
        print(f"Naruto ERROR: Could not connect to Commvault: {e}")
        return None

def send_data_to_hokage(jobs_data: list):
    if not jobs_data:
        print("Naruto: No new jobs data to send.")
        return

    hokage_url = os.getenv("HOKAGE_API_URL")
    api_key = os.getenv("AGENT_API_KEY")
    headers = {"x-agent-api-key": api_key}
    
    ingest_endpoint = f"{hokage_url}/api/v1/injest/jobs"
    
    print(f"Naruto: Preparing to send {len(jobs_data)} jobs to Hokage at {ingest_endpoint}...")

    try:
        response = requests.post(ingest_endpoint, json=jobs_data, headers=headers)
        response.raise_for_status() 
        
        print(f"Naruto: Successfully sent data to Hokage. Response: {response.json()}")

    except requests.exceptions.RequestException as e:
        print(f"Naruto ERROR: Failed to send data to Hokage: {e}")

def get_vcenter_vms(vcenter_host):
    """Connects to a specific vCenter and retrieves a list of all VM names."""
    context = ssl._create_unverified_context()
    try:
        print(f"Naruto: Connecting to vCenter at host: '{vcenter_host}'...")
        si = connect.SmartConnect(
            host=vcenter_host,
            user=os.getenv("VCENTER_USER"),
            pwd=os.getenv("VCENTER_PASSWORD"),
            disableSslCertValidation=True
        )
        if not si:
            print(f"Naruto ERROR: Could not connect to vCenter '{vcenter_host}'.")
            return None
        
        container = si.content.viewManager.CreateContainerView(
            si.content.rootFolder, [vim.VirtualMachine], True
        )
        vm_list = [vm.name for vm in container.view]
        connect.Disconnect(si)
        return vm_list
    except Exception as e:
        print(f"Naruto ERROR: Failed to get inventory from '{vcenter_host}': {e}")
        return None

# --- Commvault Connector (Definitive, Fully Automated Version) ---
def get_all_commvault_hypervisors_and_vms():
    """
    Discovers all hypervisor managers, AUTOMATICALLY extracts their network hostname,
    and gets the list of their agentless protected VMs.
    """
    commcell = None
    try:
        commcell = Commcell(
            os.getenv("CV_WEBSERVER_HOSTNAME"),
            os.getenv("CV_USERNAME"),
            os.getenv("CV_PASSWORD")
        )
        final_hypervisor_data = collections.defaultdict(list)
        print("Naruto: Analyzing all clients to discover hypervisor managers...")

        all_clients = commcell.clients.all_clients
        for idx, client_name in enumerate(all_clients.keys()):
            if idx < 3:
                continue
            if idx > 3:
                break
            print(f"Naruto: Analyzing client: {client_name}")
            try:
                client_obj = commcell.clients.get(client_name)
                
                if client_obj.agents.has_agent("Virtual Server"):
                    vs_agent = client_obj.agents.get("Virtual Server")
                    instance_name = list(vs_agent.instances.all_instances.keys())[0]
                    instance_obj = vs_agent.instances.get(instance_name)

                    try:
                        hostname = instance_obj._virtualserverinstance['vmwareVendor']['virtualCenter']['domainName']
                    except:
                        continue
                    print(f"\n--- Found Hypervisor Manager: {client_name} (Hostname: {hostname}) ---")
                    
                    protected_vm_set = set()
                    backupsets = vs_agent.backupsets
                    for bs_name in backupsets.all_backupsets:
                        print(f"  -> Analyzing backupset: {bs_name}")
                        backupset_obj = backupsets.get(bs_name)
                        subclients = backupset_obj.subclients
                        count = 0
                        for sc_name in subclients.all_subclients:
                            count += 1
                            if count > 2:
                                break
                            print(f"    -> Analyzing subclient: {sc_name}")
                            subclient_obj = subclients.get(sc_name)
                            for vm in subclient_obj.content:
                                print(f"      -> Found VM: {vm.get('display_name')}")
                                vm_name = vm.get('display_name')
                                if vm_name:
                                    protected_vm_set.add(vm_name)
                    
                    final_hypervisor_data[hostname].extend(list(protected_vm_set))
                    print(f"  -> Found {len(protected_vm_set)} agentless protected VMs.")

            except (KeyError, IndexError, TypeError):
                # This correctly and silently skips clients that are not hypervisor managers (e.g., proxies)
                continue

        return dict(final_hypervisor_data)

    finally:
        if commcell:
            print("Naruto: Mission finished. Logging out.")
            commcell.logout()

def send_assets_to_hokage(payload: dict):
    """
    Sends a prepared asset inventory payload to the Hokage platform's
    new asset ingestion API.
    """
    if not payload or not payload.get("asset_list"):
        print("Naruto: No asset data to send.")
        return

    hokage_url = os.getenv("HOKAGE_API_URL")
    api_key = os.getenv("AGENT_API_KEY")
    headers = {"x-agent-api-key": api_key}
    ingest_endpoint = f"{hokage_url}/api/v1/ingest/assets"
    
    print(f"Naruto: Preparing to send asset data for hypervisor '{payload['hypervisor_hostname']}' to Hokage...")

    try:
        response = requests.post(ingest_endpoint, json=payload, headers=headers)
        response.raise_for_status() 
        print(f"Naruto: Successfully sent asset data to Hokage. Response: {response.json()}")
    except requests.exceptions.RequestException as e:
        print(f"Naruto ERROR: Failed to send asset data to Hokage: {e}")

def process_and_send_assets(commvault_data: dict):
    """
    Orchestrates the process of getting vCenter data, constructing the payload,
    and sending it to Hokage for each discovered hypervisor.
    """
    if not commvault_data:
        print("Naruto: No hypervisor data from Commvault to process.")
        return

    # Loop through each hypervisor discovered in Commvault
    for vcenter_host, protected_vms in commvault_data.items():
        print(f"\n--- Processing Hypervisor: {vcenter_host} ---")
        
        # Get the complete inventory for this specific hypervisor
        # all_vms_from_vcenter = get_vcenter_vms(vcenter_host)
        # Construct the payload for Hokage
        ############# Temp Code, need admin vCenter access to remove this ###
        all_vms_from_vcenter = []
        asset_list_for_payload = []
        for vm_name in protected_vms:
                asset_list_for_payload.append({"asset_name": vm_name, "source_type": "commvault"})
        #################################################################
        if all_vms_from_vcenter is not None:
            # asset_list_for_payload = []
            for vm_name in all_vms_from_vcenter:
                asset_list_for_payload.append({"asset_name": vm_name, "source_type": "vcenter"})
            
            for vm_name in protected_vms:
                asset_list_for_payload.append({"asset_name": vm_name, "source_type": "commvault"})
            
            payload = {
                "hypervisor_hostname": vcenter_host,
                "asset_list": asset_list_for_payload
            }
            
            # Send the payload to Hokage
            send_assets_to_hokage(payload)
        else:
            print(f"Naruto WARNING: Could not retrieve inventory from vCenter '{vcenter_host}'. Skipping.")


def run_job_ingestion_mission():
    """
    Mission 1: Fetches recent backup jobs and sends them to Hokage.
    """
    print("\n" + "="*50)
    print(f"[{datetime.now()}] Starting Mission 1: Job Ingestion...")
    print("="*50)
    try:
        commvault_jobs = get_commvault_jobs()
        if commvault_jobs is not None:
            send_data_to_hokage(commvault_jobs)
        print("Naruto: Mission 1 Complete.")
    except Exception as e:
        print(f"Naruto ERROR: An unexpected error occurred during Mission 1: {e}")

def run_asset_reconciliation_mission():
    """
    Mission 2: Performs a full asset discovery and reconciliation with Hokage.
    """
    print("\n" + "="*50)
    print(f"[{datetime.now()}] Starting Mission 2: Asset Reconciliation...")
    print("="*50)
    try:
        commvault_data = get_all_commvault_hypervisors_and_vms()
        process_and_send_assets(commvault_data)
        print("Naruto: Mission 2 Complete.")
    except Exception as e:
        print(f"Naruto ERROR: An unexpected error occurred during Mission 2: {e}")

# Add this new function to naruto-agent/agent.py
# Add this new function to naruto-agent/agent.py

def send_alerts_to_hokage(alerts_data: list):
    """
    Sends a list of processed alerts to the Hokage platform's
    new alert ingestion API.
    """
    if not alerts_data:
        print("Naruto: No new alert data to send.")
        return

    hokage_url = os.getenv("HOKAGE_API_URL")
    api_key = os.getenv("AGENT_API_KEY")
    headers = {"x-agent-api-key": api_key}
    ingest_endpoint = f"{hokage_url}/api/v1/ingest/alerts" # <-- NEW ENDPOINT
    
    print(f"Naruto: Preparing to send {len(alerts_data)} alerts to Hokage at {ingest_endpoint}...")

    try:
        response = requests.post(ingest_endpoint, json=alerts_data, headers=headers)
        response.raise_for_status() 
        print(f"Naruto: Successfully sent alert data to Hokage. Response: {response.json()}")

    except requests.exceptions.RequestException as e:
        print(f"Naruto ERROR: Failed to send alert data to Hokage: {e}")


def get_commvault_alerts():
    """
    Connects to Commvault and fetches recent, triggered console alert events,
    correctly interpreting the integer-based severity.
    """
    commcell = None
    try:
        print("Naruto: Attempting to connect to CommServe to get console alerts...")
        commcell = Commcell(
            os.getenv("CV_WEBSERVER_HOSTNAME"),
            os.getenv("CV_USERNAME"),
            os.getenv("CV_PASSWORD")
        )
        print("Naruto: Successfully logged in to CommServe.")

        alerts_manager = commcell.alerts
        console_alerts_response = alerts_manager.console_alerts()
        
        # The actual list of alerts is inside the 'feedsList' key
        alert_list = console_alerts_response.get('feedsList', [])
        print(f"Naruto: Found {len(alert_list)} total console alert events.")
        
        # --- Severity Mapping Dictionary ---
        SEVERITY_MAP = {
            1: "Critical",
            2: "Major",
            3: "Minor",
            4: "Warning",
            5: "Information"
        }

        processed_alerts = [] 
        for alert in alert_list:
            severity_int = alert.get('severity', 5) # Default to Information if missing
            severity_str = SEVERITY_MAP.get(severity_int, "Information") # Look up the string

            # We only care about alerts that require action (not Information)
            if severity_str != "Information":
                # The detectedTime is a dictionary, the timestamp is in the 'time' sub-key
                event_time_unix = 0 # Default to epoch if parsing fails
                detected_time_value = alert.get('detectedTime')

                if isinstance(detected_time_value, dict):
                    # Case 1: It's a dictionary, look for the '_time_' sub-key
                    event_time_unix = detected_time_value.get('_time_', 0)
                elif isinstance(detected_time_value, (int, float)):
                    # Case 2: It's already a number (the Unix timestamp)
                    event_time_unix = detected_time_value
                
                # Default to now() if the timestamp is invalid (0)
                if event_time_unix == 0:
                    event_timestamp = datetime.now().isoformat() + "Z"
                else:
                    event_timestamp = datetime.fromtimestamp(event_time_unix).isoformat() + "Z"
                
                # Construct a more helpful details message
                client_name = alert.get('client', {}).get('clientName', 'N/A')
                job_id = alert.get('jobId', 'N/A')
                details = f"Client: {client_name}, Job ID: {job_id}. Criteria: {alert.get('alertcriteria', 'N/A')}. Notes: {alert.get('notes', '')}"

                processed_alerts.append({
                    "live_feed_id": alert.get('liveFeedId', 0),
                    "alert_name": alert.get('alertName', 'Unknown Alert'),
                    "severity": severity_str,
                    "event_timestamp": event_timestamp,
                    "details": details
                })
        
        print(f"Naruto: Filtered down to {len(processed_alerts)} critical/major/minor/warning alerts.")
        return processed_alerts

    except Exception as e:
        # Import traceback for detailed error logging during development
        import traceback
        traceback.print_exc()
        print(f"Naruto ERROR: An unexpected error occurred while getting alerts: {e}")
        return None
    finally:
        if commcell:
            print("Naruto: Logging out from CommServe.")
            commcell.logout()

# Add this new function to naruto-agent/agent.py

def run_alert_ingestion_mission():
    """
    Mission 3: Fetches recent critical/warning alerts and sends them to Hokage.
    """
    print("\n" + "="*50)
    print(f"[{datetime.now()}] Starting Mission 3: Alert Ingestion...")
    print("="*50)
    try:
        commvault_alerts = get_commvault_alerts()
        if commvault_alerts is not None:
            send_alerts_to_hokage(commvault_alerts)
        print("Naruto: Mission 3 Complete.")
    except Exception as e:
        print(f"Naruto ERROR: An unexpected error occurred during Mission 3: {e}")

def get_commvault_job_details(commcell: Commcell, job_id: int) -> dict:
    """
    Performs the "Phase 1" data grab for a specific job, intelligently
    finding the most relevant failure reason.
    """
    try:
        job = commcell.job_controller.get(job_id)
        
        # --- NEW, MORE ROBUST FAILURE REASON LOGIC ---
        # We check for the most specific reasons first, then fall back to more general ones.
        # This creates a priority: Pending Reason > Delay Reason > General Failure Reason.
        
        failure_summary = "No specific failure reason found." # Default value
        
        # 1. Check for a pending reason first. This is often very specific.
        pending_reason = getattr(job, 'pending_reason', '')
        if pending_reason:
            failure_summary = f"Pending Reason: {pending_reason}"
        
        # 2. If no pending reason, check for a delay reason.
        else:
            delay_reason = getattr(job, 'delay_reason', '')
            if delay_reason:
                failure_summary = f"Delay Reason: {delay_reason}"

        # 3. As a last resort, we can check the final job status if it's a generic failure.
        #    (We can expand this later if needed, but the two above are the most valuable).

        
        # --- The rest of the function remains the same ---

        raw_events = job.get_events()
        events = [
            {
                "time": evt.get('timeSource', 'N/A'), 
                "message": evt.get('description', 'No description available.')
            }
            for evt in raw_events
        ]
        
        job_details_props = job.details.get('jobDetail', {}).get('generalInfo', {})
        
        details_payload = {
            "job_id": job.job_id,
            "status": job.status,
            "start_time": job.start_time,
            "end_time": job.end_time,
            "failure_summary": failure_summary, # <-- Now contains the best reason we could find
            "data_written_gb": round(job_details_props.get('sizeOfApplication', 0) / 1024, 2),
            "throughput_gb_hr": job_details_props.get('throughput', 0),
            "events": events
        }
        return details_payload
        
    except SDKException as e:
        print(f"Naruto ERROR: Could not get details for job {job_id}: {e}")
        return {"error": str(e)}    

def listen_for_tasks(session: requests.Session):
    """
    Makes a long-polling request to Hokage to listen for new tasks.
    The connection will stay open until a task is available or it times out.
    """
    hokage_url = os.getenv("HOKAGE_API_URL")
    try:
        # We set a long timeout. The server is expected to hold this connection open.
        # print("Naruto: Listening for new missions from Hokage...")
        response = session.get(
            f"{hokage_url}/api/v1/agent/listen-for-tasks",
            timeout=300 # 5 minute timeout
        )
        
        # A 200 OK means a task was sent.
        if response.status_code == 200 and response.text:
            return response.json()
        # A 204 No Content (or other) means the poll timed out, and we should just try again.
        elif response.status_code == 204:
            # print("Naruto: Poll timed out. Re-listening...")
            return None
        else:
            print(f"Naruto WARNING: Received unexpected status code {response.status_code}. Retrying...")
            return None

    except requests.exceptions.Timeout:
        print("Naruto: Connection timed out. Re-establishing connection...")
        return None
    except requests.exceptions.RequestException as e:
        print(f"Naruto ERROR: Could not connect to listen for tasks: {e}")
        # Wait a bit before retrying on connection errors
        time.sleep(15)
        return None

# in naruto-agent/agent.py
import json

def get_commvault_logs_for_job(commcell: Commcell, job_id: int, log_files: list) -> dict:
    """
    Fetches requested log files directly from the CommServe client.
        This is a reliable method for getting central logs like JobManager.log.
        Future Enhancement: As of now we are getting logs onyl from CS but couldnt
        figure out a way on how to read from the access nodes so this has to be implemented.
    """
    print(f"Naruto: Starting log fetch from CommServe for job {job_id}, files: {log_files}")
    
    try:
        # 1. Get the Client object for the COMMSERVE itself. This is our gateway.
        #    The commcell object knows its own name.
        commserve_client_name = commcell.commserv_name
        client = commcell.clients.get(commserve_client_name)
        print(f"Naruto: Using CommServe client '{commserve_client_name}' as the log source.")

        log_data = {}
        job_id_str = str(job_id)
        
        for requested_log_file in log_files:
            try:
                key_lower = requested_log_file.lower()
                if key_lower not in log_file_map:
                    continue  # skip to next file

                requested_log_file = log_file_map[key_lower]    
                raw_log_lines = client.read_log_file(requested_log_file, complete_file=False)
                
                # 3. Filter the log lines for our specific Job ID.
                relevant_lines = []
                if raw_log_lines:
                    for line in raw_log_lines:
                        if job_id_str in line:
                            relevant_lines.append(line.strip())

                # 4. Store the results.
                log_data[requested_log_file] = "\n".join(relevant_lines) if relevant_lines else f"No lines for Job ID {job_id_str} found in {requested_log_file} on the CommServe."
                
            except SDKException as e:
                error_message = f"Naruto ERROR: Could not fetch log '{requested_log_file}' from CommServe: {repr(e)}"
                print(error_message)
                log_data[requested_log_file] = error_message
                
        return log_data
        
    except SDKException as e:
        # This will catch errors if we can't get the CommServe client object.
        print(f"Naruto FATAL ERROR: Could not get context for job {job_id}: {repr(e)}")
        return {"error": f"Could not get context for job {job_id}: {repr(e)}"}
    
def submit_task_update(session: requests.Session, hokage_url: str, task_id: int, payload: dict, status: str):
    """
    Submits an update for a task, providing either the result (on success)
    or an error payload (on failure).
    """
    try:
        # Note the new endpoint URL: /update
        url = f"{hokage_url}/api/v1/agent/tasks/{task_id}/update"
        
        # The payload now has a defined structure
        update_payload = {
            "status": status,
            "result": payload 
        }
        
        response = session.post(url, json=update_payload)
        response.raise_for_status()
        print(f"Naruto: Successfully submitted '{status}' update for task {task_id}.")
    except requests.exceptions.RequestException as e:
        print(f"Naruto ERROR: Could not submit task update for task {task_id}: {e}")

# Threads to create and run 1 the scheduled mission and 2 to listen for tasks 
# in naruto-agent/agent.py, after the mission functions

def scheduler_thread_worker(api_session, hokage_url):
    """This function contains the logic for the scheduled data collection."""
    print("Scheduler Thread: Started.")
    
    # --- Define the schedule for our missions ---
    # We pass the session and URL to the mission functions
    schedule.every(30).minutes.do(run_job_ingestion_mission, session=api_session, hokage_url=hokage_url)
    schedule.every(5).minutes.do(run_alert_ingestion_mission, session=api_session, hokage_url=hokage_url)
    schedule.every(24).hours.do(run_asset_reconciliation_mission, session=api_session, hokage_url=hokage_url)

    # --- Run missions once immediately on startup ---
    print("Scheduler Thread: Performing initial data collection on startup...")
    run_job_ingestion_mission()
    run_alert_ingestion_mission()
    run_asset_reconciliation_mission()
    print("Scheduler Thread: Initial data collection complete. Starting scheduled runs...")

    # --- Main loop to run the scheduler ---
    while True:
        schedule.run_pending()
        time.sleep(1)

def listener_thread_worker(api_session, hokage_url):
    """This function contains the logic for listening for on-demand tasks."""
    print("Listener Thread: Started. Listening for missions from Hokage...")
    
    while True:
        try:
            task_data = listen_for_tasks(api_session)
            
            if task_data and 'id' in task_data:
                task_id = task_data['id']
                task_type = task_data['task_type']
                print(f"Listener Thread: Received new task #{task_id} of type '{task_type}'")

                try:
                    commcell = Commcell(os.getenv("CV_WEBSERVER_HOSTNAME"), os.getenv("CV_USERNAME"), os.getenv("CV_PASSWORD"))
                    
                    result_payload = None
                    if task_type == "GET_JOB_DETAILS":
                        job_id_to_fetch = int(task_data['task_payload']['job_id'])
                        result_payload = get_commvault_job_details(commcell, job_id_to_fetch)
                    elif task_type == "GET_SPECIFIC_LOGS":
                        payload = task_data['task_payload']
                        job_id_to_fetch = int(payload['job_id'])
                        logs_to_fetch = payload['logs_to_fetch']
                        result_payload = get_commvault_logs_for_job(commcell, job_id_to_fetch, logs_to_fetch)
                    
                    commcell.logout()
                    submit_task_update(api_session, hokage_url, task_id, result_payload, status="complete")

                except Exception as e:
                    print(f"Listener Thread ERROR: Task #{task_id} failed: {repr(e)}")
                    error_payload = {"error": f"Agent failed to execute task: {repr(e)}"}
                    submit_task_update(api_session, hokage_url, task_id, error_payload, status="failed")
        
        except Exception as e:
            print(f"Listener Thread FATAL: An error occurred in the main loop: {repr(e)}")
            print("Listener Thread: Restarting listen loop after 30 seconds...")
            time.sleep(30)

# --- FINAL MAIN EXECUTION BLOCK ---
"""
Future Enhancement: 
1. As of now we are getting logs onyl from CS but couldnt
figure out a way on how to read from the access nodes so this has to be implemented.
"""
if __name__ == "__main__":
    load_dotenv()
    HOKAGE_URL = os.getenv("HOKAGE_API_URL")
    AGENT_API_KEY = os.getenv("AGENT_API_KEY")

    api_session = requests.Session()
    api_session.headers.update({"x-agent-api-key": AGENT_API_KEY})

    print("--- Naruto Agent Initializing ---")
    
    # --- Create the two threads ---
    # The 'daemon=True' means that if the main program exits, these threads will be killed automatically.
    scheduler = threading.Thread(target=scheduler_thread_worker, args=(api_session, HOKAGE_URL), daemon=True)
    listener = threading.Thread(target=listener_thread_worker, args=(api_session, HOKAGE_URL), daemon=True)

    # --- Start the threads ---
    scheduler.start()
    listener.start()

    print("--- Naruto Agent is now running in multi-mission mode (Scheduled & On-Demand) ---")
    print("Press Ctrl+C to stop the agent.")
    
    # --- Keep the main thread alive ---
    # The main program will just sit here and wait. Since the worker threads are daemons,
    # when you press Ctrl+C to stop this main thread, the others will stop too.
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print("\nNaruto Agent shutting down.")