#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace kiss_icp_ros::input {
struct Field { std::string name; uint32_t offset; uint8_t type; uint32_t count; };
struct Cloud {
    const uint8_t* data; std::size_t size;
    uint32_t width,height,point_step,row_step;
    bool bigendian;
    std::vector<Field> fields;
};
struct Options { bool deskew=true; int time_unit=3; bool absolute=true; double max_scan_duration=1.0; };
struct Frame {
    std::vector<std::array<double,3>> points;
    std::vector<double> timestamps;
    int64_t reference_ns;
};
template<class T> T read(const uint8_t* data,bool bigendian) {
    std::array<uint8_t,sizeof(T)> bytes;
    std::copy_n(data,sizeof(T),bytes.begin());
    const uint16_t probe=1;
    const bool host_big=*reinterpret_cast<const uint8_t*>(&probe)==0;
    if (host_big!=bigendian) std::reverse(bytes.begin(),bytes.end());
    T value; std::memcpy(&value,bytes.data(),sizeof(T)); return value;
}
inline Field field(const Cloud& cloud,const std::string& name) {
    const auto it=std::find_if(cloud.fields.begin(),cloud.fields.end(),[&](const auto& f){return f.name==name;});
    if (it==cloud.fields.end()) throw std::invalid_argument("Missing PointCloud2 field: "+name);
    const std::size_t size=it->type==8?8:(it->type==7||it->type==6?4:(it->type==2?1:0));
    if (size==0 || it->count!=1 || uint64_t(it->offset)+size>cloud.point_step)
        throw std::invalid_argument("Invalid PointCloud2 field: "+name);
    return *it;
}
inline Frame parse(const Cloud& cloud,int64_t header_ns,const Options& options) {
    if (header_ns<0 || options.time_unit<0 || options.time_unit>3 || !std::isfinite(options.max_scan_duration) || options.max_scan_duration<=0)
        throw std::invalid_argument("Invalid cloud timing options");
    if (!cloud.width || !cloud.height || !cloud.point_step || !cloud.data ||
        uint64_t(cloud.width)*cloud.point_step>cloud.row_step ||
        uint64_t(cloud.height-1)*cloud.row_step+uint64_t(cloud.width)*cloud.point_step>cloud.size)
        throw std::invalid_argument("Empty or truncated PointCloud2 layout");
    const auto x=field(cloud,"x"),y=field(cloud,"y"),z=field(cloud,"z");
    if (x.type!=7 || y.type!=7 || z.type!=7) throw std::invalid_argument("XYZ must be FLOAT32");
    Field time{"",0,0,0},tag{"",0,0,0};
    if (options.deskew) {
        for (const auto& f:cloud.fields) if (f.name=="timestamp" || f.name=="time" || f.name=="t") { time=field(cloud,f.name); break; }
        if (time.type!=6 && time.type!=7 && time.type!=8) throw std::invalid_argument("Deskew requires UINT32/FLOAT32/FLOAT64 point timestamps");
    }
    for (const auto& f:cloud.fields) if (f.name=="tag") {
        tag=field(cloud,"tag");
        if (tag.type!=2) throw std::invalid_argument("Livox tag must be UINT8");
        break;
    }
    Frame result{{},{},header_ns};
    const std::size_t count=std::size_t(cloud.width)*cloud.height;
    result.points.reserve(count); if (options.deskew) result.timestamps.reserve(count);
    double first=std::numeric_limits<double>::infinity(),last=-first;
    constexpr long double units_ns[]{1e9L,1e6L,1e3L,1};
    for (uint32_t row=0;row<cloud.height;++row) for (uint32_t col=0;col<cloud.width;++col) {
        const auto* p=cloud.data+std::size_t(row)*cloud.row_step+std::size_t(col)*cloud.point_step;
        double offset=0;
        if (options.deskew) {
            const double raw=time.type==8?read<double>(p+time.offset,cloud.bigendian):
                (time.type==7?double(read<float>(p+time.offset,cloud.bigendian)):double(read<uint32_t>(p+time.offset,cloud.bigendian)));
            offset=double((static_cast<long double>(raw)*units_ns[options.time_unit]-(options.absolute?header_ns:0))/1e9L);
            if (options.absolute && offset>=-1e-6 && offset<0) offset=0;
            if (!std::isfinite(offset) || offset<0 || offset>options.max_scan_duration)
                throw std::invalid_argument("Point timestamp outside scan duration; check units and absolute/relative setting");
            first=std::min(first,offset); last=std::max(last,offset);
        }
        const std::array<double,3> point{read<float>(p+x.offset,cloud.bigendian),read<float>(p+y.offset,cloud.bigendian),read<float>(p+z.offset,cloud.bigendian)};
        if (!std::isfinite(point[0]) || !std::isfinite(point[1]) || !std::isfinite(point[2])) continue;
        if (tag.type && (p[tag.offset]&0x30)!=0 && (p[tag.offset]&0x30)!=0x10) continue;
        result.points.push_back(point); if (options.deskew) result.timestamps.push_back(offset);
    }
    if (result.points.size()<3) throw std::invalid_argument("Insufficient finite cloud points");
    if (options.deskew) {
        if (!(last-first>1e-9)) throw std::invalid_argument("Deskew point timestamps have zero span");
        for (double& t:result.timestamps) t=(t-first)/(last-first);
        const long double stamp=header_ns+static_cast<long double>((first+last)/2)*1e9L;
        if (stamp>std::numeric_limits<int64_t>::max()) throw std::invalid_argument("Scan timestamp overflows ROS time");
        result.reference_ns=std::llround(stamp);
    }
    return result;
}
}  // namespace kiss_icp_ros::input
