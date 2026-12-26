import { useState, type FormEvent } from "react";

import { DeviceCard } from "../components/DeviceCard";
import { Loaded, PageTitle } from "../components/ui";
import { useLoad } from "../hooks/useLoad";
import { api } from "../services/api";

export function Dashboard() {
  const { data, error, reload } = useLoad(api.devices, 5000);
  const [notice, setNotice] = useState("");

  async function pair(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    try {
      const result = await api.claim(String(new FormData(form).get("code")));
      setNotice(
        result.approval_status === "approved"
          ? `You already have access to ${result.device_name}.`
          : `Request sent. Ask your friend to tick "See my screen" on ${result.device_name}.`,
      );
      form.reset();
      await reload();
    } catch (problem) {
      setNotice((problem as Error).message);
    }
  }

  const watchable = data?.filter((d) => !d.is_owner || d.my_access) ?? null;
  return (
    <>
      <PageTitle title="Dashboard" />
      <form onSubmit={pair} className="card mb-6 flex flex-wrap items-end gap-3">
        <label className="text-sm">
          Pairing code from your friend
          <input className="field mt-1 w-48 font-mono uppercase" name="code" required placeholder="ABCD-2345" />
        </label>
        <button className="btn btn-primary">Request access</button>
        {notice && (
          <p role="status" className="w-full text-sm">
            {notice}
          </p>
        )}
      </form>
      <Loaded data={watchable} error={error} empty="No devices yet. Enter a pairing code above.">
        {(devices) => (
          <div className="grid gap-4 lg:grid-cols-2">
            {devices.map((device) => (
              <DeviceCard key={device.id} device={device} />
            ))}
          </div>
        )}
      </Loaded>
    </>
  );
}
