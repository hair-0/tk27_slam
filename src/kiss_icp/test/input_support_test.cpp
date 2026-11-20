#include "input_support.hpp"
#include <iostream>
namespace ki=kiss_icp_ros::input;
int checks=0;
void check(bool value) { ++checks; if (!value) throw std::runtime_error("Cloud regression failed"); }
template<class F> void rejects(F fn) {
    ++checks;
    try { fn(); } catch (const std::invalid_argument&) { return; }
    throw std::runtime_error("Invalid cloud was accepted");
}
template<class T> void write(std::vector<uint8_t>& data,std::size_t offset,T value) { std::memcpy(data.data()+offset,&value,sizeof(T)); }
int main() {
    try {
        constexpr int64_t stamp=2000000000;
        std::vector<uint8_t> bytes(4*26);
        for (int i=0;i<4;++i) {
            write(bytes,i*26,float(i+1)); write(bytes,i*26+4,2.0f); write(bytes,i*26+8,3.0f);
            write(bytes,i*26+18,double(stamp+i*20000000));
        }
        ki::Cloud cloud{bytes.data(),bytes.size(),4,1,26,104,false,{{"x",0,7,1},{"y",4,7,1},{"z",8,7,1},{"tag",16,2,1},{"timestamp",18,8,1}}};
        const auto baseline=ki::parse(cloud,stamp,{});
        check(baseline.points.size()==4); check(baseline.reference_ns==stamp+30000000);
        check(baseline.timestamps.front()==0); check(baseline.timestamps.back()==1);
        bytes[16]=0x20;
        const auto filtered=ki::parse(cloud,stamp,{});
        check(filtered.points.size()==3); check(filtered.points[0][0]==2); check(std::abs(filtered.timestamps[0]-1.0/3)<1e-9);
        check(filtered.reference_ns==baseline.reference_ns); bytes[16]=0;
        write(bytes,0,std::numeric_limits<float>::quiet_NaN()); check(ki::parse(cloud,stamp,{}).points.size()==3); write(bytes,0,1.0f);
        auto modified=cloud; modified.size--; rejects([&]{ki::parse(modified,stamp,{});});
        modified=cloud; modified.fields.back().type=7; rejects([&]{ki::parse(modified,stamp,{});});
        modified=cloud; modified.fields.pop_back(); rejects([&]{ki::parse(modified,stamp,{});});
        const auto no_deskew=ki::parse(modified,stamp,{false,3,true,1});
        check(no_deskew.timestamps.empty()); check(no_deskew.reference_ns==stamp);
        modified=cloud; modified.fields.back().offset=25; rejects([&]{ki::parse(modified,stamp,{});});
        rejects([&]{ki::parse(cloud,stamp,{true,4,true,1});});
        rejects([&]{ki::parse(cloud,stamp,{true,3,true,0.01});});
        for (int i=0;i<4;++i) write(bytes,i*26+18,double(stamp));
        rejects([&]{ki::parse(cloud,stamp,{});});
        for (int i=0;i<4;++i) write(bytes,i*26+18,double(i*20));
        const auto relative=ki::parse(cloud,stamp,{true,1,false,1});
        check(relative.reference_ns==stamp+30000000);
        for (int i=0;i<4;++i) write(bytes,i*26+18,double(stamp+i*20000000));
        // Unaligned fields in a big-endian, organized cloud with row padding.
        std::vector<uint8_t> organized(2*60);
        for (int i=0;i<4;++i) {
            const std::size_t to=(i/2)*60+(i%2)*26;
            std::copy_n(bytes.data()+i*26,26,organized.data()+to);
            for (const auto& field:cloud.fields) {
                const std::size_t width=field.type==8?8:(field.type==7?4:1);
                std::reverse(organized.begin()+to+field.offset,organized.begin()+to+field.offset+width);
            }
        }
        modified=cloud; modified.data=organized.data(); modified.size=organized.size(); modified.width=2; modified.height=2; modified.row_step=60; modified.bigendian=true;
        const auto endian=ki::parse(modified,stamp,{});
        check(endian.points==baseline.points); check(endian.timestamps==baseline.timestamps); check(endian.reference_ns==baseline.reference_ns);
        write(bytes,18,std::numeric_limits<double>::quiet_NaN()); rejects([&]{ki::parse(cloud,stamp,{});});
        std::cout<<"PASS: "<<checks<<" cloud-input assertions\n";
    } catch (const std::exception& error) { std::cerr<<error.what()<<'\n'; return 1; }
}
