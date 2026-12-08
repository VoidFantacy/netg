#include "frozen.inc"

namespace e258 {
using namespace e183;
using e254::Ledger;
using e216::IdSet;
#include "compiler.inc"

struct Table {
    int capacity;
    std::vector<int32_t> ids;
    std::vector<uint8_t> counts;

    Table(const json& config, const Posting& hubs, size_t nbase)
        : capacity(config.at("B")),
          ids(read_raw<int32_t>(fs::path(config.at("path"))/
              ("B"+std::to_string(capacity)+".ids.i32"))),
          counts(read_raw<uint8_t>(fs::path(config.at("path"))/
              ("B"+std::to_string(capacity)+".counts.i8"))) {
        require(capacity > 0 && capacity <= 128 && ids.size() == hubs.H*size_t(capacity)
                && counts.size() == hubs.H, "table shape");
        for (size_t slot=0; slot<hubs.H; ++slot) {
            require(counts[slot] <= capacity, "posting count");
            std::set<int32_t> unique;
            for (int j=0; j<counts[slot]; ++j) {
                const int id = ids[slot*capacity+j];
                require(id>=0 && size_t(id)<nbase && unique.insert(id).second, "posting ID");
            }
        }
    }
};

std::vector<float> queries_for(const json& c) {
    const Matrix q(c.at("queries"));
    if (!c.contains("rows")) return q.copy();
    const auto rows = read_raw<int32_t>(c.at("rows").get<std::string>());
    require(rows.size()==c.at("eval_n") && std::is_sorted(rows.begin(),rows.end())
            && std::adjacent_find(rows.begin(),rows.end())==rows.end(), "frozen selected rows");
    std::vector<float> result;
    result.reserve(rows.size()*q.d);
    for (const auto i : rows) {
        require(i>=0 && size_t(i)<q.n, "physical row");
        result.insert(result.end(),q.row(i),q.row(i)+q.d);
    }
    return result;
}

// E253's native squared-L2 scoring and strict arrival-order merge.
void score_l2(const Ledger& work, faiss::DistanceComputer& dc, faiss::idx_t* ids,
              float* d, int k) {
    using Record = Posting::Record;
    if (!work.exact) return;
    if (k==1) {
        for (int j=0;j<work.exact;++j) {
            const float value=dc(work.ids[j]);
            if (!std::isfinite(value)) throw std::runtime_error("non-finite native L2");
            if (value<d[0]) {ids[0]=work.ids[j];d[0]=value;}
        }
    } else {
        std::array<Record,e254::max_K> heap;
        const auto end=heap.begin()+k;
        for (int j=0;j<k;++j) heap[j]={ids[j],d[j],uint32_t(j),false};
        std::make_heap(heap.begin(),end,Posting::better);
        for (int j=0;j<work.exact;++j) {
            const float value=dc(work.ids[j]);
            if (!std::isfinite(value)) throw std::runtime_error("non-finite native L2");
            if (value>=heap.front().distance) continue;
            std::pop_heap(heap.begin(),end,Posting::better);
            heap[k-1]={work.ids[j],value,uint32_t(k+j),false};
            std::push_heap(heap.begin(),end,Posting::better);
        }
        std::sort(heap.begin(),end,Posting::better);
        for (int j=0;j<k;++j) {ids[j]=heap[j].id;d[j]=heap[j].distance;}
    }
}

using Stages = std::array<double,4>;

template<bool trace, bool l2>
void batch(acsg::IndexACSGFlat& idx, Router& router, Posting& hubs, e254::Pools* scorer,
           const std::vector<float>& queries, Batch& packet, int l, const Table* table,
           std::vector<Stages>& stages) {
    idx.acsg.search_L = l;
    const int k = packet.k, d = idx.d;
    std::vector<std::vector<acsg::EnterPoint>> entries(packet.n);
    for (size_t i=0; i<packet.n; ++i) {
        Clock::time_point start;
        if constexpr (trace) start = Clock::now();
        const auto route = router.route(queries.data()+i*d);
        for (int j=0; j<3; ++j) {
            packet.entries[3*i+j] = route.ids[j];
            packet.profile_distances[3*i+j] = route.distances[j];
            entries[i].emplace_back(route.ids[j],1.f);
        }
        if constexpr (trace) stages[i][0] = seconds(start)*1e6;
    }

    faiss::VisitedTable visited(idx.ntotal);
    std::unique_ptr<faiss::DistanceComputer> dc(acsg::storage_distance_computer(idx.storage));
    std::vector<acsg::Neighbor> scratch;
    std::array<faiss::idx_t,100> ids;
    for (size_t i=0; i<packet.n; ++i) {
        Clock::time_point start;
        if constexpr (trace) start = Clock::now();
        dc->set_query(queries.data()+i*d);
        visited.advance();
        auto* distances = packet.distances.data()+i*k;
        idx.acsg.search_new(*dc,k,ids.data(),distances,visited,2,entries[i],&scratch);
        if constexpr (trace) {
            stages[i][1] = seconds(start)*1e6;
            start = Clock::now();
        }
        if (table) {
            Ledger plan;
            IdSet<512> seen;
            for (int j=0; j<k; ++j) seen.add(ids[j]);
            for (const auto id : e254::route_at(packet,i)) {
                const int row = hubs.lookup(id,nullptr);
                if (row < 0) throw std::runtime_error("routed label");
                const auto* targets = table->ids.data()+size_t(row)*table->capacity;
                for (int j=0; j<table->counts[row]; ++j) {
                    const auto candidate = targets[j];
                    if (seen.has(candidate)) continue;
                    seen.add(candidate);
                    plan.ids[plan.exact++] = candidate;
                }
            }
            if constexpr (trace) {
                stages[i][2] = seconds(start)*1e6;
                start = Clock::now();
            }
            if constexpr (l2) score_l2(plan,*dc,ids.data(),distances,k);
            else scorer->score(plan,*dc,ids.data(),distances,k,false);
            if constexpr (trace) stages[i][3] = seconds(start)*1e6;
        }
        std::copy_n(ids.begin(),k,packet.ids.begin()+i*k);
    }
}

struct Job {
    int k, l;
    std::string arm;
};

template<bool trace, bool l2>
void run(const json& c) {
    check_threads(c);
    const fs::path root = c.at("output_dir");
    fs::create_directories(root);
    json binding;
    auto idx = load_index(c,binding);
    require(l2 == (c.at("metric_id")==1),"bound metric dispatch");
    idx->acsg.set_flat_ip_batch4_enabled(!l2);
    Router router(c.at("router"),idx->d,idx->ntotal);
    Posting hubs(c.at("table"),idx->ntotal);
    require(std::set<int32_t>(router.ids.begin(),router.ids.end()) ==
            std::set<int32_t>(hubs.labels.begin(),hubs.labels.end()),"router table alignment");
    std::map<std::string,Table> tables;
    for (const auto& item : c.at("tables").items())
        tables.try_emplace(item.key(),item.value(),hubs,idx->ntotal);
    std::unique_ptr<e254::Pools> scorer;
    if (!tables.empty()) scorer = std::make_unique<e254::Pools>(fs::path(c.at("table")),idx->ntotal);
    const auto queries = queries_for(c);
    const size_t n = queries.size()/idx->d;
    require(queries.size()==n*size_t(idx->d) && n==c.at("eval_n"),"query shape");

    for (const auto& group : c.at("schedule")) {
        const int k = group.front().at("K");
        const std::string name = group.front().at("group");
        const auto final = root/name;
        if (fs::exists(final/"complete.json")) continue;
        fs::path work = final.string()+".work";
        while (fs::exists(work)) work += ".retry";
        fresh_dir(work);
        std::vector<Job> jobs;
        for (const auto& row : group) {
            Job job{row.at("K"),row.at("L"),row.at("arm")};
            require(job.k==k && (k==1 || k==100) && job.l>=k,"true K and L");
            jobs.push_back(job);
        }
        Batch warm(std::min(n,size_t(256)),k), destination(n,k);
        std::vector<std::string> first(jobs.size());
        std::vector<Stages> stages(trace?n:0);
        const int rounds = c.value("rounds",2);
        require(rounds==2 || (rounds==1 && tables.empty() && !trace),"two complete repeats");
        for (int rep=0; rep<rounds; ++rep) {
            for (size_t i=0; i<jobs.size(); ++i) {
                const size_t pos = rep ? jobs.size()-1-i : i;
                const auto& job = jobs[pos];
                const auto* table = job.arm=="GT10" ? nullptr : &tables.at(job.arm);
                const auto dest = work/(job.arm+"_L"+std::to_string(job.l));
                check_threads(c);
                batch<false,l2>(*idx,router,hubs,scorer.get(),queries,warm,job.l,table,stages);
                const auto start = Clock::now();
                {
                    Batch source(n,k);
                    batch<trace,l2>(*idx,router,hubs,scorer.get(),queries,source,job.l,table,stages);
                    copy_packet(source,destination);
                    asm volatile("" :: "g"(destination.ids.data()),"g"(source.ids.data()) : "memory");
                }
                const double wall = seconds(start);
                check_threads(c);
                validate(destination,idx->ntotal);
                const auto checksum = packet_sha(destination);
                if (!rep) {
                    first[pos] = checksum;
                    destination.save(dest/"raw",false);
                } else {
                    require(checksum==first[pos],"repeat packet identity");
                }
                if constexpr (trace) {
                    auto* data = reinterpret_cast<const char*>(stages.data());
                    std::ofstream file(dest/("stages"+std::to_string(rep)+".f64"),std::ios::binary);
                    file.write(data,stages.size()*sizeof(Stages));
                    require(bool(file),"stage persistence");
                }
                const json log{{"method",job.arm},{"K",k},{"L",job.l},{"n",n},{"rep",rep},
                    {"seconds",wall},{"qps",n/wall},{"order",i},{"cpu",sched_getcpu()},
                    {"threads",process_threads()},{"sha256",checksum},{"instrumented",trace}};
                fresh_json(dest/("round"+std::to_string(rep)+".json"),log);
                std::cout << log.dump() << std::endl;
            }
        }
        fresh_json(work/"complete.json",{{"points",jobs.size()},{"batches",rounds*jobs.size()}});
        fs::rename(work,final);
    }
    fresh_json(root/"complete.json",{{"status","PASS_E258_NATIVE"},{"binding",binding},
        {"instrumented",trace},{"reads_gt",false}});
}
}

int main(int argc, char** argv) {
    using namespace e258;
    try {
        require(argc==3,"benchmark compile|normal|profile CONFIG");
        const std::string mode = argv[1];
        const auto c = read_json(argv[2]);
        if (mode=="compile") compile_table(c);
        else if (mode=="normal" && c.at("metric_id")==1) run<false,true>(c);
        else if (mode=="normal") run<false,false>(c);
        else if (mode=="profile" && c.at("metric_id")==1) run<true,true>(c);
        else if (mode=="profile") run<true,false>(c);
        else throw std::runtime_error("unknown mode");
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "E258 " << error.what() << std::endl;
        return 1;
    }
}
