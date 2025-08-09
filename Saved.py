# agent.py - A final, targeted script to inspect the Hypervisor's INSTANCE object.
import os
import pprint
from cvpysdk.commcell import Commcell
from dotenv import load_dotenv

load_dotenv()

def inspect_hypervisor_instance():
    """Finds the specified hypervisor client, gets its VSA instance,
    and prints all of its properties."""
    commcell = None
    try:
        commcell = Commcell(
            os.getenv("CV_WEBSERVER_HOSTNAME"),
            os.getenv("CV_USERNAME"),
            os.getenv("CV_PASSWORD")
        )
        print("Naruto: Logged in to CommServe.")
        
        hypervisor_client_name = os.getenv("CV_VIRTUALIZATION_CLIENT")
        if not hypervisor_client_name:
            print("Naruto ERROR: Please set CV_VIRTUALIZATION_CLIENT in your .env file.")
            return

        print(f"\n--- Getting client object for: '{hypervisor_client_name}' ---")
        client_obj = commcell.clients.get(hypervisor_client_name)
        
        print(f"\n--- Getting 'Virtual Server' agent from client ---")
        vs_agent = client_obj.agents.get("Virtual Server")
        
        print(f"\n--- Getting the instance manager from the agent ---")
        instances = vs_agent.instances
        
        # Get the name of the first instance (e.g., 'vmware', 'VMInstance')
        instance_name = list(instances.all_instances.keys())[0]
        print(f"  -> Found instance named: '{instance_name}'")

        print(f"\n--- Getting the full Instance object ---")
        instance_obj = instances.get(instance_name)

        print("\n--- THIS IS IT: Inspecting all attributes of the INSTANCE object ---")
        print("--- Search this output for your real network hostname ---")
        
        # Use vars() to get all attributes of the instance object as a dictionary
        pprint.pprint(vars(instance_obj))

    except Exception as e:
        import traceback
        traceback.print_exc()
    finally:
        if commcell:
            print("\nNaruto: Mission finished. Logging out.")
            commcell.logout()

# --- Main Execution Block ---
if __name__ == "__main__":
    inspect_hypervisor_instance()
