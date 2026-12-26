import { DeviceCard } from "../components/DeviceCard";
import { Loaded, PageTitle } from "../components/ui";
import { useLoad } from "../hooks/useLoad";
import { api } from "../services/api";

export function Devices() {
  const { data, error, reload } = useLoad(api.devices, 5000);
  const run = (action: Promise<unknown>) => action.then(reload).catch((e: Error) => alert(e.message));

  return (
    <>
      <PageTitle title="Devices" />
      <Loaded data={data} error={error} empty="No devices yet.">
        {(devices) => (
          <div className="space-y-4">
            {devices.map((device) => (
              <DeviceCard key={device.id} device={device}>
                {device.is_owner && (
                  <div className="mt-4 border-t border-slate-100 pt-3">
                    <h3 className="text-sm font-medium">Who has access</h3>
                    {device.authorized_viewers
                      .filter((v) => v.approval_status === "approved" || v.approval_status === "pending")
                      .map((viewer) => (
                        <div key={viewer.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                          <span>
                            {viewer.username} ({viewer.approval_status})
                          </span>
                          <button className="btn" onClick={() => run(api.removeViewer(device.id, viewer.id))}>
                            Revoke access
                          </button>
                        </div>
                      ))}
                    <button
                      className="btn mt-2 text-red-700"
                      onClick={() =>
                        confirm(`Remove ${device.device_name}?`) && run(api.removeDevice(device.id))
                      }
                    >
                      Remove device
                    </button>
                  </div>
                )}
              </DeviceCard>
            ))}
          </div>
        )}
      </Loaded>
    </>
  );
}
