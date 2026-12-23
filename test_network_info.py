from client.modules.network_info import get_network_info

info = get_network_info()

print("\n========== NETWORK INFORMATION ==========")
print(f"Hostname : {info['hostname']}")

for interface in info["interfaces"]:
    print(f"\nInterface : {interface['name']}")
    print(f"Active : {interface['is_up']}")
    print(f"MTU : {interface['mtu']}")
    print(f"Speed : {interface['speed_mbps']} Mbps")
    print(f"Bytes sent : {interface['bytes_sent']}")
    print(f"Bytes received : {interface['bytes_received']}")
    print(f"Primary : {interface.get('is_primary')}")
    print(f"Valid IPv4 : {interface.get('has_valid_ipv4')}")
    for address in interface["addresses"]:
        print(f"  {address['type']} : {address['address']}")
