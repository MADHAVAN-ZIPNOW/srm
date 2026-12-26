import { Play } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import type { Device } from "../services/api";
import { Badge, when } from "./ui";

export function DeviceCard({ device, children }: { device: Device; children?: ReactNode }) {
  const permissions = device.my_permissions;
  return (
    <article className="card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">{device.device_name}</h2>
          <p className="text-sm text-slate-500">
            {device.operating_system} · Last connected {when(device.last_seen)}
          </p>
        </div>
        <Badge tone={device.status === "online" ? "green" : "grey"}>{device.status}</Badge>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {device.is_owner && <Badge tone="blue">Your device</Badge>}
        {device.my_access === "pending" && <Badge>Waiting for approval on that laptop</Badge>}
        {permissions?.viewing && <Badge tone="green">View</Badge>}
        {permissions?.recording && <Badge tone="green">Record</Badge>}
        {permissions?.remote_control && <Badge tone="green">Control</Badge>}
        {permissions?.viewing &&
          (device.status === "online" ? (
            <Link className="btn btn-primary ml-auto" to={`/live/${device.id}`}>
              <Play size={16} aria-hidden /> Open
            </Link>
          ) : (
            <span className="ml-auto text-sm text-slate-500">Offline</span>
          ))}
      </div>
      {children}
    </article>
  );
}
