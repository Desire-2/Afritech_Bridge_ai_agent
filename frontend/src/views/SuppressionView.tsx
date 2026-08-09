import {useQuery} from '@tanstack/react-query';
import {listSuppression} from '../api';
import {SuppressionEntry} from '../types';
import {DataTable, Column} from '../components/DataTable';
import {Chip} from '../components/ui';
import {PageIntro} from '../components/panels';

export default function SuppressionView() {
  const query = useQuery({queryKey: ['suppression'], queryFn: ({signal}) => listSuppression({signal})});

  const columns: Column<SuppressionEntry>[] = [
    {key: 'kind', label: 'Kind', render: (r) => <Chip>{r.kind}</Chip>},
    {key: 'value', label: 'Value', render: (r) => r.value},
    {key: 'reason', label: 'Reason', render: (r) => r.reason},
    {key: 'source', label: 'Source', render: (r) => <span className="small muted">{r.source}</span>},
  ];

  return (
    <>
      <PageIntro title="Suppression list" sub="Unsubscribes, bounces and complaints — contacts here are never contacted again." />
      <div className="card" style={{marginTop: 12}}>
        <DataTable
          columns={columns}
          rows={query.data ?? []}
          rowKey={(r, i) => `${r.value}-${i}`}
          loading={query.isLoading}
          error={query.isError ? (query.error as Error).message : null}
          onRetry={() => query.refetch()}
          emptyTitle="Suppression list is empty"
          emptyHint="Entries are added automatically when contacts opt out or bounce."
        />
      </div>
    </>
  );
}
